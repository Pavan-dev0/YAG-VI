import tempfile
import json
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from yagvi.tools import a2f


def assert_depth_tagged(value,path="report"):
    if isinstance(value,dict) and {"value","depth"}.issubset(value):
        assert value["depth"] in {"exact","header-derived","unknown","exact for physical lines; logical record count sampled"} or str(value["depth"]).startswith(("sampled(","measured(","projected("))
    elif isinstance(value,dict):
        for key,child in value.items(): assert_depth_tagged(child,f"{path}.{key}")
    elif isinstance(value,list):
        for index,child in enumerate(value): assert_depth_tagged(child,f"{path}[{index}]")
    elif isinstance(value,(int,float)) and not isinstance(value,bool):
        raise AssertionError(f"untagged report number at {path}: {value}")


class A2fTests(unittest.TestCase):
    def test_zephyr_path_date_is_used_only_when_all_path_dates_agree(self):
        self.assertEqual(a2f._timestamp_reference_date(
            "zephyr/2022_06_08-13_32_45/Record 3_2022_06_08-13_32_45_Accel.csv"), "2022-06-08")
        self.assertIsNone(a2f._timestamp_reference_date(
            "zephyr/2022_06_08-13_32_45/Record 3_2022_06_09-13_32_45_Accel.csv"))
        self.assertIsNone(a2f._timestamp_reference_date("e4/A033DE_220617-015615/BVP.csv"))

    def test_live_projection_separates_fixed_setup_time_from_stream_rate(self):
        done=4_900_000_000; total=139_654_253_020
        projected=a2f._live_total_projection(done,total,44.5,22.0)
        expected=44.5+(total-done)/(done/(44.5-22.0))
        self.assertAlmostEqual(projected,expected)
        self.assertLess(projected,1200)

    def test_family_projection_handles_private_worker_zipinfo_and_bad_slope(self):
        candidates=[]; original=[]
        for archive,size in (("a.zip",1000),("b.zip",2000)):
            member=zipfile.ZipInfo("e4/session/BVP.csv"); member.file_size=size; member.compress_size=size//2
            candidates.append((Path(archive),None,member)); original.append(member)
        worker_copy=zipfile.ZipInfo(original[0].filename); worker_copy.file_size=original[0].file_size; worker_copy.compress_size=original[0].compress_size
        model=a2f._pilot_projection(candidates,[("a.zip",worker_copy,.8)],1.0,workers=1,bootstrap_iterations=0)
        self.assertEqual(model["remaining_uncompressed_bytes"],2000)
        self.assertGreater(model["families"]["e4/BVP"]["rate_bytes_per_second"],0)
        rate,overhead=a2f._fit_family_rate([(original[0],.9),(original[1],.1)])
        self.assertGreater(rate,0)
        self.assertEqual(overhead,0)

    def test_archive_partition_is_deterministic_and_exclusive(self):
        with tempfile.TemporaryDirectory() as temp:
            candidates=[]
            for i in range(4):
                path=Path(temp)/f"archive-{i}.zip"
                with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("e4/BVP.csv",("1\n64\n"+"1\n"*(i+1)).encode())
                archive=zipfile.ZipFile(path,"r")
                candidates.append((path,archive,archive.infolist()[0]))
            try:
                first=a2f._partition_archive_members(candidates,2)
                second=a2f._partition_archive_members(candidates,2)
                names=lambda bins:[[p.name for p,_ in batch] for batch in bins]
                self.assertEqual(names(first),names(second))
                flat=[p.name for batch in first for p,_ in batch]
                self.assertEqual(sorted(flat),sorted(p.name for p,_,_ in candidates))
                self.assertEqual(len(flat),len(set(flat)))
            finally:
                for _,archive,_ in candidates: archive.close()

    def test_archive_workers_serialize_journal_and_keep_full_r4_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); candidates=[]
            for i,member_name in enumerate(("e4/BVP.csv","zephyr/s_ECG.csv")):
                path=root/f"archive-{i}.zip"
                with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as zf:
                    body="1\n64\n1\n2\n" if member_name.startswith("e4") else "Timestamp,ECG\n0,1\n1,2\n"
                    zf.writestr(member_name,body)
                archive=zipfile.ZipFile(path,"r")
                candidates.append((path,archive,archive.infolist()[0]))
            journal=a2f.R4Journal(root/"journal.sqlite","run","audit")
            progress=a2f.ProgressWriter(root/"progress.json",root,2,sum(m.file_size for _,_,m in candidates))
            try:
                population=a2f._annotate_population(candidates)
                import hashlib
                population_hash=hashlib.sha256(json.dumps(population,sort_keys=True,separators=(",",":")).encode()).hexdigest()
                run=a2f._run_archive_workers(candidates,workers=2,journal=journal,heartbeat=progress,
                    run_id="run",audit_id="audit",chunk_size=8,read_chunk_size=16,seed=0,small_limit=1024,
                    phase="pilot",population_hash=population_hash,result_prefix="results.json")
                rows=journal.records(); sizes={(p.name,m.filename):m.file_size for p,_,m in candidates}
                self.assertEqual(run["completed"],2)
                self.assertFalse(run["failures"])
                self.assertEqual(run["workers"],2)
                self.assertTrue(a2f.verify_r4_records(sizes,rows))
                self.assertEqual({r["phase"] for r in rows},{"pilot"})
            finally:
                journal.close_durable()
                for _,archive,_ in candidates: archive.close()

    def test_independent_full_r4_verifier_requires_exact_completion_evidence(self):
        from yagvi.tools.a2f_r4_verify import verify_full
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); population=[{"archive":"a.zip","member":"x.csv","uncompressed_bytes":5}]
            import hashlib
            digest=hashlib.sha256(json.dumps(population,sort_keys=True,separators=(",",":")).encode()).hexdigest()
            pop_path=root/"population.json"; pop_path.write_text(json.dumps({"files":population,"csv_count":1,"population_hash":digest}))
            journal=a2f.R4Journal(root/"r4.sqlite","r","a")
            journal.mark("a.zip","x.csv",phase="pilot",open_attempt=1,open_result="success",decompression_started=1,
                decompression_completed=1,eof_reached=1,bytes_consumed=5,central_directory_size=5,crc_ok=1,
                result_status="complete",result_reference="report.json#x",result_payload='{"result":{}}',population_hash=digest)
            journal.close_durable()
            good=verify_full(pop_path,root/"r4.sqlite",audit_id="a",run_id="r")
            self.assertTrue(good["ok"])
            conn=a2f.sqlite3.connect(root/"r4.sqlite")
            conn.execute("UPDATE member_pass SET crc_ok=0 WHERE audit_id='a'"); conn.commit(); conn.close()
            bad=verify_full(pop_path,root/"r4.sqlite",audit_id="a",run_id="r")
            self.assertFalse(bad["ok"])

    def test_e4_numeric_fast_parser_matches_reference_and_falls_back_on_ragged_rows(self):
        lines=[b"1,2,3",b"-4.5,nan,6e2",b"inf,0,-7"]
        fast=a2f._numeric_summary(lines,3,"sampled(3/3)",allow_fast=True)
        reference=a2f._numeric_summary(lines,3,"sampled(3/3)",allow_fast=False)
        self.assertEqual(fast,reference)
        ragged=[b"1,2,3",b"4,,6"]
        with mock.patch.object(a2f.np,"genfromtxt",wraps=a2f.np.genfromtxt) as fallback:
            result=a2f._numeric_summary(ragged,3,"sampled(2/2)",allow_fast=True)
        fallback.assert_called_once()
        self.assertEqual(result["rows"],2)

    def test_e4_larger_read_buffer_preserves_sampled_windows(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"read-buffer.zip"
            content=("1400000000\n64\n"+"".join(f"{i},{i+1},{i+2}\n" for i in range(120))).encode()
            with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("e4/s/ACC.csv",content)
            with zipfile.ZipFile(path) as archive:
                member=archive.getinfo("e4/s/ACC.csv")
                small=a2f._scan_e4(archive,member,32,91)
            with zipfile.ZipFile(path) as archive:
                member=archive.getinfo("e4/s/ACC.csv")
                large=a2f._scan_e4(archive,member,32,91,read_chunk_size=128)
        self.assertEqual(small,large)

    def test_empatica_member_single_pass_rows_and_header_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "one.zip"
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("e4/s1/ACC.csv", "1400000000.125\n32\n1,2,3\n4,5,6\n7,8,9\n")
                archive.writestr("images/p.jpg", b"not decoded")
            with zipfile.ZipFile(path) as archive:
                member = archive.getinfo("e4/s1/ACC.csv")
                calls = []
                original = archive.open
                def counted(item, *args, **kwargs):
                    calls.append(item.filename if isinstance(item, zipfile.ZipInfo) else item)
                    return original(item, *args, **kwargs)
                archive.open = counted
                result = a2f._scan_e4(archive, member, 8, 0)
                self.assertEqual(calls, [member.filename])
                self.assertEqual(result["data_rows"]["value"], 3)
                self.assertEqual(result["declared_rate_hz"], {"value": 32.0, "depth": "header-derived"})
                self.assertEqual(result["member_open_count"]["value"], 1)
                self.assertEqual(archive.getinfo("images/p.jpg").file_size, len(b"not decoded"))

    def test_seeded_chunk_selection_is_repeatable(self):
        self.assertEqual(a2f._chunks(100_000, 1024, "e4/s/BVP.csv", 19),
                         a2f._chunks(100_000, 1024, "e4/s/BVP.csv", 19))

    def test_ibi_event_series_has_no_declared_fixed_rate(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "ibi.zip"
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("e4/s1/IBI.csv", "1400000000.0\n0.75,0.81\n1.56,0.78\n")
            with zipfile.ZipFile(path) as archive:
                result = a2f._scan_e4(archive, archive.getinfo("e4/s1/IBI.csv"), 4096, 0)
            self.assertEqual(result["data_rows"]["value"], 2)
            self.assertEqual(result["declared_rate_hz"]["depth"], "unknown")

    def test_archive_inventory_counts_images_without_opening(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "mix.zip"
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("e4/s/BVP.csv", "1400000000\n64\n1\n2\n")
                archive.writestr("docs/info.txt", "inventory only")
            with zipfile.ZipFile(path) as archive:
                inventory, records, _ = a2f._archive_summary(path, archive, 8, 1, 1024, only_members=set())
                self.assertEqual(inventory["member_types"][".txt"]["value"], 1)
                self.assertEqual(inventory["member_types"][".csv"]["value"], 1)
                self.assertEqual(records, [])

    def test_e4_quote_count_and_chunk_boundary_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"quoted.zip"
            with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("e4/s/BVP.csv",b"123456789\n64\n\"10\n11\"\n777777777\n")
            with zipfile.ZipFile(path) as archive:
                member=archive.getinfo("e4/s/BVP.csv")
                result=a2f._scan_e4(archive,member,5,0,small_limit=1024)
            self.assertTrue(result["contains_quote_characters"]["value"])
            self.assertEqual(result["physical_rows_including_metadata"]["value"],5)
            self.assertEqual(result["data_rows"]["value"],2)
            self.assertEqual(result["data_rows"]["depth"],"exact")
            self.assertEqual(result["metadata_lines"], ["123456789","64"])
            self.assertEqual(result["sampled_values"][0]["maximum"]["value"],777777777.0)

    def test_large_quoted_e4_reports_physical_line_depth(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"large.zip"
            with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("e4/s/EDA.csv",b"1\n4\n\"a\nb\"\n")
            with zipfile.ZipFile(path) as archive:
                member=archive.getinfo("e4/s/EDA.csv")
                result=a2f._scan_e4(archive,member,4,0,small_limit=1)
            self.assertEqual(result["data_rows"]["depth"],"exact for physical lines; logical record count sampled")

    def test_r4_journal_is_unique_and_completeness_is_verified(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"one.zip"
            with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("record.csv","Timestamp,Value\n0,1\n1,2\n")
            with zipfile.ZipFile(path) as archive:
                member=archive.getinfo("record.csv"); opens=[]; original=archive.open
                def counted(item,*args,**kwargs):
                    opens.append(item.filename); return original(item,*args,**kwargs)
                archive.open=counted
                journal=a2f.R4Journal(Path(temp)/"members.sqlite","run")
                result,elapsed,profile=a2f._member_scan(path,archive,member,journal=journal,run_id="run",
                    chunk_size=8,seed=0,small_limit=1024)
                rows=journal.records()
                self.assertEqual(opens,[member.filename]); self.assertTrue(rows[0]["eof_reached"])
                self.assertEqual(rows[0]["bytes_consumed"],member.file_size)
                self.assertTrue(a2f.verify_r4_records({(path.name,member.filename):member.file_size},rows))
                self.assertIn("read_decompress",profile); self.assertIn("lf_count",profile)
                self.assertIn("quote_detection",profile); self.assertIn("sampled_parsing",profile)
                self.assertIn("timestamp_glucose",profile)
                with self.assertRaises(RuntimeError):
                    a2f._member_scan(path,archive,member,journal=journal,run_id="run",chunk_size=8,seed=0,small_limit=1024)
                journal.close_durable()

    def test_member_results_are_deterministic_and_failed_stream_is_journaled(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"repeat.zip"
            with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("record.csv","Timestamp,Value\n0,1\n1,2\n2,3\n")
            with zipfile.ZipFile(path) as archive:
                member=archive.getinfo("record.csv")
                first_journal=a2f.R4Journal(Path(temp)/"first.sqlite","first")
                first,_,_=a2f._member_scan(path,archive,member,journal=first_journal,run_id="first",chunk_size=16,seed=4,small_limit=1024)
                first_journal.close_durable()
            with zipfile.ZipFile(path) as archive:
                member=archive.getinfo("record.csv")
                second_journal=a2f.R4Journal(Path(temp)/"second.sqlite","second")
                second,_,_=a2f._member_scan(path,archive,member,journal=second_journal,run_id="second",chunk_size=16,seed=4,small_limit=1024)
                second_journal.close_durable()
            self.assertEqual(first,second)
            with zipfile.ZipFile(path) as archive:
                member=archive.getinfo("record.csv"); journal=a2f.R4Journal(Path(temp)/"failed.sqlite","failed")
                with mock.patch.object(a2f,"_scan_csv",side_effect=ValueError("fixture parse failure")):
                    with self.assertRaises(ValueError):
                        a2f._member_scan(path,archive,member,journal=journal,run_id="failed",chunk_size=16,seed=4,small_limit=1024)
                row=journal.records()[0]
                self.assertEqual(row["result_status"],"failed")
                self.assertEqual(row["decompression_started"],1)
                self.assertEqual(row["decompression_completed"],0)
                self.assertFalse(a2f.verify_r4_records({(path.name,member.filename):member.file_size},[row]))
                journal.close_durable()

    def test_representative_pilot_covers_modalities_sizes_and_ratios(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"c1_raw.zip"
            with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as archive:
                for name,data in (("e4/s/BVP.csv",b"1"),("e4/s/ACC.csv",b"x"*1000),
                                  ("zephyr/s_x_ECG.csv",b"2"),("zephyr/s_x_Accel.csv",b"y"*1200)):
                    archive.writestr(name,data)
            with zipfile.ZipFile(path) as archive:
                candidates=[(path,archive,m) for m in archive.infolist()]
                pilot=a2f._representative_pilot(candidates,0)
                self.assertEqual({a2f._modality(m) for _,_,m in pilot},{a2f._modality(m) for _,_,m in candidates})
                projection=a2f._pilot_projection(candidates,[(m,0.25) for _,_,m in pilot],1.0)
                self.assertAlmostEqual(projection["projected_total_seconds"],1.0+projection["projected_remaining_seconds"])
                self.assertEqual(projection["remaining_uncompressed_bytes"],sum(m.file_size for _,_,m in candidates)-projection["pilot_bytes"])

    def test_pilot_selector_covers_all_archives_families_strata_and_largest_deterministically(self):
        candidates=[]
        for archive_index in range(10):
            path=Path(f"a{archive_index:02}_raw.zip")
            for family,route in (("e4/BVP","e4/s/BVP.csv"),("zephyr/ecg","zephyr/s_ECG.csv")):
                for size_index,size in enumerate((100,500,2000)):
                    info=zipfile.ZipInfo(route.replace("s/",f"s{size_index}/"))
                    info.file_size=size*(archive_index+1); info.compress_size=int(info.file_size*.55)
                    info.compress_type=zipfile.ZIP_DEFLATED
                    candidates.append((path,None,info))
        one=a2f._representative_pilot(candidates,seed=17,target_bytes=10_000_000)
        two=a2f._representative_pilot(candidates,seed=17,target_bytes=10_000_000)
        keys=lambda values:[(p.name,m.filename) for p,_,m in values]
        self.assertEqual(keys(one),keys(two))
        self.assertEqual({p.name for p,_,_ in one},{p.name for p,_,_ in candidates})
        self.assertEqual(len(keys(one)),len(set(keys(one))))
        self.assertIn(max(candidates,key=lambda x:x[2].file_size)[2].filename,{m.filename for _,_,m in one})
        self.assertLessEqual(sum(m.file_size>500_000_000 for _,_,m in one),2)
        rows=a2f._annotate_population(candidates)
        heavy={r["family"] for r in rows if sum(x["uncompressed_bytes"] for x in rows if x["family"]==r["family"])>=.05*sum(x["uncompressed_bytes"] for x in rows)}
        selected_rows=[r for r in rows if (r["archive"],r["member"]) in set(keys(one))]
        for family in heavy:
            self.assertEqual({r["size_stratum"] for r in selected_rows if r["family"]==family},{"small","medium","large"})
        selected_bytes=sum(m.file_size for _,_,m in one)
        self.assertLessEqual(selected_bytes,10_000_000)

    def test_path_families_keep_unknown_and_scanner_route_distinct(self):
        self.assertEqual(a2f._modality(zipfile.ZipInfo("e4/session/BVP.csv")),"e4/BVP")
        self.assertEqual(a2f._modality(zipfile.ZipInfo("e4/session/EDA(1).csv")),"e4/unclassified")
        self.assertEqual(a2f._modality(zipfile.ZipInfo("zephyr/session/a_ECG.csv")),"zephyr/ecg")
        self.assertEqual(a2f._modality(zipfile.ZipInfo("zephyr/session/unexpected.csv")),"zephyr/unclassified")
        self.assertEqual(a2f._modality(zipfile.ZipInfo("other.csv")),"unclassified")

    def test_family_projection_accounts_for_member_intercept_and_is_not_double_counted(self):
        candidates=[]; scanned=[]; true_time=0.0
        for family,rate in (("zephyr/ecg",8_000_000.0),("e4/BVP",20_000_000.0)):
            for i,size in enumerate((100_000,500_000,2_000_000,5_000_000)):
                info=zipfile.ZipInfo(("zephyr" if family.startswith("zephyr") else "e4")+f"/s{i}/x_{'ECG' if family.startswith('zephyr') else 'BVP'}.csv")
                if family.startswith("e4"):
                    info=zipfile.ZipInfo(f"e4/s{i}/BVP.csv")
                info.file_size=size; info.compress_size=size//2
                archive=Path(f"a{i%2}_raw.zip"); candidates.append((archive,None,info))
                sec=.012+size/rate; scanned.append((info,sec)); true_time+=sec
        projection=a2f._pilot_projection(candidates,scanned,sum(t for _,t in scanned))
        self.assertEqual(projection["remaining_uncompressed_bytes"],0)
        self.assertAlmostEqual(projection["projected_total_seconds"],true_time,delta=true_time*.01)
        self.assertEqual(set(projection["families"]),{"zephyr/ecg","e4/BVP"})
        self.assertGreaterEqual(projection["bootstrap_95_percent_seconds"][0],0)
        self.assertLessEqual(projection["bootstrap_95_percent_seconds"][0],projection["projected_total_seconds"])
        self.assertGreaterEqual(projection["bootstrap_95_percent_seconds"][1],projection["projected_total_seconds"])

    def test_synthetic_model_over_real_population_beats_first_archive_negative_control(self):
        population_path=Path(__file__).resolve().parents[1]/"reports/audit/physiocgm_population.json"
        if not population_path.exists(): self.skipTest("real central-directory population artifact is unavailable")
        population=json.loads(population_path.read_text())["files"]
        candidates=[]; lookup={}
        for row in population:
            member=zipfile.ZipInfo(row["member"]); member.file_size=row["uncompressed_bytes"]; member.compress_size=row["compressed_bytes"]
            path=Path(row["archive"]); candidates.append((path,None,member)); lookup[(path.name,member.filename)]=row
        families=sorted({r["family"] for r in population}); rates={f:(8+3*i)*1_000_000 for i,f in enumerate(families)}
        archives=sorted({p.name for p,_,_ in candidates}); factors=[.72,.82,.92,1.02,1.12,1.22,.78,.88,1.08,1.18]
        archive_factor={name:factors[i] for i,name in enumerate(archives)}; fixed=.012
        def synthetic_time(path,member):
            family=lookup[(path.name,member.filename)]["family"]
            return fixed+member.file_size/(rates[family]*archive_factor[path.name])
        truth=sum(synthetic_time(p,m) for p,_,m in candidates)
        selected,_=a2f._select_pilot_with_reasons(candidates,seed=0)
        measured=[(m,synthetic_time(p,m)) for p,_,m in selected]
        current=sum(seconds for _,seconds in measured)
        corrected=a2f._pilot_projection(candidates,measured,current)["projected_total_seconds"]
        first_archive=archives[0]; pool=[x for x in candidates if x[0].name==first_archive]
        grouped={}
        for item in pool: grouped.setdefault(a2f._modality(item[2]),[]).append(item)
        old=[]
        for family,items in sorted(grouped.items()):
            ordered=sorted(items,key=lambda x:(x[2].file_size,x[2].filename))
            for label,group in (("small",ordered[:max(1,(len(ordered)+3)//4)]),("large",ordered[-max(1,(len(ordered)+3)//4):])):
                compression=sorted(group,key=lambda x:(x[2].compress_size/max(1,x[2].file_size),x[2].filename))
                old.append(compression[len(compression)//2])
            compression=sorted(ordered,key=lambda x:(x[2].compress_size/max(1,x[2].file_size),x[2].filename))
            old.extend((compression[0],compression[-1]))
        old={(p.name,m.filename):(p,a,m) for p,a,m in old}.values()
        old_measured=[(m,synthetic_time(p,m)) for p,_,m in old]; old_elapsed=sum(t for _,t in old_measured)
        baseline=a2f._pilot_projection(candidates,old_measured,old_elapsed)["projected_total_seconds"]
        corrected_error=abs(corrected-truth)/truth; baseline_error=abs(baseline-truth)/truth
        self.assertLessEqual(corrected_error,.10)
        self.assertGreater(baseline_error,corrected_error)
        self.assertEqual({p.name for p,_,_ in selected},set(archives))
        self.assertEqual({p.name for p,_,_ in old},{first_archive})

    def test_locked_runtime_and_pilot_cap_decision_bands(self):
        self.assertEqual(a2f._pilot_decision(1080,119),"recommend_continue")
        self.assertEqual(a2f._pilot_decision(1080.1,119),"human_review")
        self.assertEqual(a2f._pilot_decision(1200,119),"human_review")
        self.assertEqual(a2f._pilot_decision(1200.1,119),"hard_stop_runtime")
        self.assertEqual(a2f._pilot_decision(900,120.1),"hard_stop_pilot_time")
        self.assertEqual(a2f._pilot_decision(900,10,failed=True),"hard_stop_pilot_error")

    def test_pilot_manifest_binding_resume_reuse_and_independent_r4_verifier(self):
        from yagvi.tools.a2f_r4_verify import verify_pilot
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); raw=root/"raw"/"physiocgm_remaining"; raw.mkdir(parents=True)
            out=root/"reports"/"audit"; out.mkdir(parents=True)
            (root/"configs").mkdir(); (root/"configs/audit.yaml").write_text("seed: 0\na2f:\n  sample_seed: 3\n  pilot_target_bytes: 10000\n  pilot_max_seconds: 120\n")
            (root/"manifests").mkdir(); (root/"manifests/raw_manifest.json").write_text('{"files":[]}')
            for i in range(10):
                with zipfile.ZipFile(raw/f"c{i:02}_raw.zip","w",compression=zipfile.ZIP_STORED) as z:
                    z.writestr(f"e4/s{i}/BVP.csv","1400000000\n64\n1\n2\n")
            total=sum((raw/f"c{i:02}_raw.zip").stat().st_size for i in range(10))
            path_map={"raw_root":root/"raw","reports_root":root/"reports","manifests_root":root/"manifests"}
            open_names=[]; original=zipfile.ZipFile.open
            def counted(self,name,*args,**kwargs):
                if isinstance(name,zipfile.ZipInfo) and name.filename.endswith(".csv"): open_names.append((self.filename,name.filename))
                return original(self,name,*args,**kwargs)
            with (mock.patch.object(a2f,"load_paths",return_value=path_map),
                  mock.patch.object(a2f,"stamp_artifact",return_value=None),
                  mock.patch.object(a2f,"EXPECTED_PILOT_CSV_MEMBERS",10),
                  mock.patch.object(a2f,"EXPECTED_PILOT_CSV_BYTES",10*len("1400000000\n64\n1\n2\n")),
                  mock.patch.object(zipfile.ZipFile,"open",counted)):
                result=a2f.run_a2f_pilot(repository_root=root)
                first_open_count=len(open_names)
                resumed=a2f.run_a2f_pilot(repository_root=root)
            self.assertEqual(result["pilot"]["r4_independent_verification"]["ok"],True)
            self.assertEqual(resumed["run_id"],result["run_id"])
            self.assertEqual(len(open_names),first_open_count)
            manifest_path=out/f"pilot_manifest.{a2f.CODE_VERSION}.json"; manifest=json.loads(manifest_path.read_text())
            self.assertEqual(manifest["population_hash"],result["population_hash"])
            self.assertEqual(len({(x["archive"],x["member"]) for x in manifest["selected_members"]}),manifest["actual_selected_member_count"])
            journal_path=Path(result["pilot"]["journal"])
            independently=verify_pilot(manifest_path,journal_path)
            self.assertTrue(independently["ok"],independently)
            self.assertTrue(independently["inventory_verified"])
            self.assertEqual(independently["expected_rows"],independently["completed_rows"])
            self.assertFalse((out/"PhysioCGM.done.json").exists())

    def test_progress_heartbeat_is_throttled_and_terminal_write_occurs(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"heartbeat.json"; writer=a2f.ProgressWriter(path,Path(temp),10,100,interval=0.05)
            with mock.patch.object(Path,"write_text",autospec=True,wraps=Path.write_text) as write:
                writer.add_bytes(1); writer.add_bytes(1); writer.add_bytes(1)
                self.assertEqual(write.call_count,0)
                time.sleep(0.06); writer.add_bytes(1)
                writer.file_done(4); writer.maybe_write(force=True)
                self.assertEqual(write.call_count,2)

    def test_run_persists_pilot_and_reuses_each_member_without_reopen(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); raw=root/"raw"/"physiocgm_remaining"; raw.mkdir(parents=True)
            out=root/"reports"/"audit"; out.mkdir(parents=True)
            (root/"configs").mkdir(); (root/"configs/audit.yaml").write_text("a2f:\n  chunk_size_bytes: 8\n  small_quoted_csv_max_bytes: 1024\n  max_projected_seconds: 99999\n  sample_seed: 1\n  workers: 1\n")
            (root/"manifests").mkdir(); (root/"manifests/raw_manifest.json").write_text('{"files":[]}')
            archive_path=raw/"c1_subject_raw.zip"
            with zipfile.ZipFile(archive_path,"w",compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("e4/s/BVP.csv","1\n64\n1\n2\n")
                archive.writestr("zephyr/s_ECG.csv","Timestamp,ECG\n0,1\n1,2\n")
            path_map={"raw_root":root/"raw","reports_root":root/"reports","manifests_root":root/"manifests"}
            opens=[]; original=zipfile.ZipFile.open
            def counted(self,name,*args,**kwargs):
                if isinstance(name,zipfile.ZipInfo) and name.filename.lower().endswith(".csv"):
                    opens.append(name.filename)
                return original(self,name,*args,**kwargs)
            with mock.patch.object(a2f,"load_paths",return_value=path_map), mock.patch.object(a2f,"stamp_artifact",return_value=None), mock.patch.object(zipfile.ZipFile,"open",counted):
                result=a2f.run_a2f(repository_root=root)
                opened_after_first_run=len(opens)
                resumed=a2f.run_a2f(repository_root=root)
            self.assertTrue((out/"A2f.pilot.json").exists())
            pilot=json.loads((out/"A2f.pilot.json").read_text())
            assert_depth_tagged(pilot)
            self.assertTrue(pilot["projection"]["pilot_members"])
            self.assertEqual(sorted(opens),["e4/s/BVP.csv","zephyr/s_ECG.csv"])
            self.assertEqual(resumed["status"],"skipped_valid_done_marker")
            self.assertEqual(len(opens),opened_after_first_run)
            self.assertEqual(result["status"],"complete",result.get("streams"))
            assert_depth_tagged(result)
            self.assertEqual(result["streams"]["BVP"]["declared_rate_hz"],{"value":64.0,"depth":"header-derived"})
            self.assertEqual(result["streams"]["BVP"]["rate_empirically_verified"],{"value":False,"depth":"exact"})
            self.assertEqual(result["streams"]["ECG"]["native_sampling_rate_hz"]["value"],1.0)
            self.assertTrue(result["streams"]["ECG"]["native_sampling_rate_hz"]["depth"].startswith("sampled("))
            self.assertTrue((out/"PhysioCGM.done.json").exists())
            timing=(out/"timing_A2f.md").read_text()
            assert_depth_tagged(json.loads(timing.split("\n",2)[2]))
            for stage in ("read_decompress","lf_count","quote_detection","sampled_parsing","timestamp_glucose",
                          "heartbeat_progress_write_seconds","final_serialization_and_atomic_writes"):
                self.assertIn(stage,timing)

    def test_runtime_projection_stops_before_remaining_members(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); raw=root/"raw"/"physiocgm_remaining"; raw.mkdir(parents=True)
            out=root/"reports"/"audit"; out.mkdir(parents=True)
            (root/"configs").mkdir(); (root/"configs/audit.yaml").write_text("a2f:\n  chunk_size_bytes: 8\n  small_quoted_csv_max_bytes: 1024\n  max_projected_seconds: 0\n  sample_seed: 1\n  workers: 1\n")
            (root/"manifests").mkdir(); (root/"manifests/raw_manifest.json").write_text('{"files":[]}')
            archive_path=raw/"c1_subject_raw.zip"
            with zipfile.ZipFile(archive_path,"w",compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("e4/s/BVP.csv","1\n64\n1\n2\n")
                archive.writestr("e4/s2/BVP.csv","1\n64\n3\n4\n")
                archive.writestr("e4/s3/BVP.csv","1\n64\n5\n6\n")
                archive.writestr("e4/s/ACC.csv","1\n32\n1,2,3\n2,3,4\n")
                archive.writestr("zephyr/s_ECG.csv","Timestamp,ECG\n0,1\n1,2\n")
            path_map={"raw_root":root/"raw","reports_root":root/"reports","manifests_root":root/"manifests"}
            opens=[]; original=zipfile.ZipFile.open
            def counted(self,name,*args,**kwargs):
                if isinstance(name,zipfile.ZipInfo) and name.filename.lower().endswith(".csv"): opens.append(name.filename)
                return original(self,name,*args,**kwargs)
            with mock.patch.object(a2f,"load_paths",return_value=path_map), mock.patch.object(zipfile.ZipFile,"open",counted):
                result=a2f.run_a2f(repository_root=root)
            self.assertEqual(result["status"],"runtime_projection_exceeded")
            assert_depth_tagged(result)
            pilot=json.loads((out/"A2f.pilot.json").read_text())
            pilot_names=sorted(item.split(":",1)[1] for item in pilot["projection"]["pilot_members"])
            self.assertEqual(sorted(opens),pilot_names)
            self.assertEqual(len(opens),5)
            self.assertFalse((out/"PhysioCGM.done.json").exists())

    def test_representative_selection_can_cover_fixture_without_remainder(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); raw=root/"raw"/"physiocgm_remaining"; raw.mkdir(parents=True)
            out=root/"reports"/"audit"; out.mkdir(parents=True)
            (root/"configs").mkdir(); (root/"configs/audit.yaml").write_text("a2f:\n  chunk_size_bytes: 8\n  small_quoted_csv_max_bytes: 1024\n  max_projected_seconds: 3\n  sample_seed: 1\n  workers: 1\n")
            (root/"manifests").mkdir(); (root/"manifests/raw_manifest.json").write_text('{"files":[]}')
            archive_path=raw/"c1_subject_raw.zip"
            with zipfile.ZipFile(archive_path,"w",compression=zipfile.ZIP_DEFLATED) as archive:
                for i in range(3):
                    archive.writestr(f"e4/s{i}/BVP.csv","1\n64\n1\n2\n")
                    archive.writestr(f"e4/s{i}/ACC.csv","1\n32\n1,2,3\n2,3,4\n")
                archive.writestr("zephyr/s_ECG.csv","Timestamp,ECG\n0,1\n1,2\n")
            path_map={"raw_root":root/"raw","reports_root":root/"reports","manifests_root":root/"manifests"}
            real_scan=a2f._member_scan; real_projection=a2f._pilot_projection; production_calls=[]
            real_monotonic=time.monotonic; offset=[0.0]
            def slowed_production(*args,**kwargs):
                if kwargs.get("result_reference") is None:
                    production_calls.append(args[2].filename); offset[0]=10.0
                return real_scan(*args,**kwargs)
            def feasible_projection(candidates,scanned,seconds,workers=1):
                projection=real_projection(candidates,scanned,seconds,workers=workers)
                projection["projected_remaining_seconds"]=0.0
                return projection
            with mock.patch.object(a2f,"load_paths",return_value=path_map), mock.patch.object(a2f,"_pilot_projection",side_effect=feasible_projection), \
                 mock.patch.object(a2f,"_member_scan",side_effect=slowed_production), mock.patch.object(a2f.time,"monotonic",side_effect=lambda:real_monotonic()+offset[0]):
                result=a2f.run_a2f(repository_root=root)
            self.assertEqual(result["status"],"complete")
            self.assertFalse(production_calls)
            self.assertTrue((out/"PhysioCGM.done.json").exists())

    def test_stopped_report_uses_snapshot_without_reopening_archives(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); out=root/"reports"/"audit"; out.mkdir(parents=True)
            (root/"manifests").mkdir(); (root/"manifests/raw_manifest.json").write_text('{"files":[]}')
            (out/"A2f.run-state.json").write_text(json.dumps({"run_id":"r","inventory":[]}))
            paths={"raw_root":root/"raw","reports_root":root/"reports","manifests_root":root/"manifests"}
            with mock.patch.object(a2f,"load_paths",return_value=paths), mock.patch.object(zipfile,"ZipFile",side_effect=AssertionError("archive reopened")):
                report=a2f.write_stopped_report(repository_root=root,elapsed_seconds=1,files_done=1,files_total=2,observed_mb_s=1,projected_total_seconds=2000)
            self.assertEqual(report["status"],"runtime_stopped_incomplete")


if __name__ == "__main__":
    unittest.main()
