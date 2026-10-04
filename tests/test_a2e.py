import csv
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np

from yagvi.tools import a2a, a2e


class A2eFixtureTests(unittest.TestCase):
    def test_data_bearing_hours_and_interval_difference(self):
        # Hand-built participant: exact rows / verified rate.
        hours=a2e.data_bearing_hours(64*3600,64)
        self.assertEqual(hours,1.0)
        self.assertEqual(a2e.interval_minus_data_bearing(1.25,64*3600,64),0.25)

    def test_split_date_time_crosses_midnight_monotonically(self):
        combined,fmt,monotonic=a2e.combine_date_time(["2014-10-01","2014-10-02"],["23:59:59.500","00:00:00.000"])
        self.assertTrue(monotonic)
        self.assertEqual(combined[1],"2014-10-02 00:00:00.000")
        self.assertIn("%Y",fmt)

    def test_split_date_time_minute_resolution_records_format(self):
        summary=a2a._timestamp_summary(["date","time","glucose"],
            np.asarray([["2014-10-01","23:59","100"],["2014-10-02","00:01","101"]],dtype=object),",",[0],"sampled(1/1)")
        self.assertEqual(summary["parse_format"],"%Y-%m-%d %H:%M")
        self.assertEqual(summary["timestamp_resolution_seconds"]["value"],60.0)
        self.assertTrue(summary["timestamps_quantized"]["value"])
        self.assertTrue(summary["monotonic"]["value"])

    def test_regression_recovers_millisecond_quantization_at_three_rates(self):
        for rate in (4,32,64):
            t=(np.arange(0,200,dtype=float)/rate*1_000_000_000).round().astype("int64")
            estimate=a2a._regression_interval(t)
            self.assertAlmostEqual(1/estimate,rate,delta=0.12)

    def test_slash_date_timestamp_uses_session_date_and_recovers_rate(self):
        values=np.asarray([[f"02/10/2014 10:56:{44+i//250:02d}.{(i%250)*4:03d}"] for i in range(1000)],dtype=object)
        summary=a2a._timestamp_summary(["Time"],values,",",[0],"sampled(1/1)","2014-10-02")
        self.assertEqual(summary["parse_format"],"%d/%m/%Y %H:%M:%S.%f")
        self.assertAlmostEqual(summary["rate_hz"]["value"],250,delta=0.1)
        self.assertEqual(summary["timestamp_resolution_seconds"]["value"],0.001)
        self.assertTrue(summary["timestamps_quantized"]["value"])

    def test_ambiguous_slash_date_without_reference_is_unknown(self):
        values=np.asarray([["02/10/2014 10:56:44.420"],["02/10/2014 10:56:44.424"]],dtype=object)
        summary=a2a._timestamp_summary(["Time"],values,",",[0],"sampled(1/1)")
        self.assertEqual(summary["parse_format"],"unknown")
        self.assertIsNone(summary.get("rate_hz",{}).get("value"))

    def test_mixed_zip_sparse_csv_and_image_inventory(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"fixture.zip"
            rows="time,value\n"+"".join(f"{i/4:.3f},{i}\n" for i in range(2000))
            with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as z:
                z.writestr("p01/session/EDA.csv",rows)
                z.writestr("p01/images/photo.jpg",b"not decoded")
            with zipfile.ZipFile(path) as z:
                infos=z.infolist(); image=next(x for x in infos if x.filename.endswith(".jpg"))
                self.assertEqual(image.file_size,len(b"not decoded"))
                member=next(x for x in infos if x.filename.endswith(".csv"))
                opened=[]; original_open=z.open
                def counted_open(item,*args,**kwargs):
                    opened.append(item.filename if isinstance(item,zipfile.ZipInfo) else item)
                    return original_open(item,*args,**kwargs)
                z.open=counted_open
                result=a2a._chunked_member_scan(z,member,dataset_id="fixture",seed=13,delimiter=",",has_header=True)
                self.assertEqual(opened,[member.filename])
                self.assertEqual(result["decompression_passes"]["value"],1)
                self.assertLess(len(result["sampled_chunks"]["value"]),2000)
                self.assertEqual(result["row_count"]["value"],2000)
                self.assertAlmostEqual(result["sampled_timestamp_summary"]["rate_hz"]["value"],4,places=9)
                self.assertNotIn(image.filename,opened)  # non-signal image inventory never opens or decodes it

    def test_small_quoted_csv_counts_logical_records(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"quoted.zip"
            with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as z:
                z.writestr("p1/food.csv",'time,note\n2020-01-01 00:00:00,"meal, one\ncontinued"\n')
            with zipfile.ZipFile(path) as z:
                result=a2a._chunked_member_scan(z,z.infolist()[0],dataset_id="d1namo",seed=2,delimiter=",",has_header=True)
            self.assertEqual(result["row_count"]["value"],1)
            self.assertEqual(result["row_count"]["depth"],"exact")
            self.assertEqual(result["logical_record_count_method"],"full quote-aware parse")

    def test_two_glucose_types_stay_distinct_in_sample_counts(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"glucose.csv"
            path.write_text("Date,Time,Type,Value\n2020-01-01,23:58,cgm,100\n2020-01-02,00:03,manual,105\n",encoding="utf-8")
            with zipfile.ZipFile(Path(temp)/"g.zip","w",compression=zipfile.ZIP_DEFLATED) as z:
                z.write(path,"001/glucose.csv")
            with zipfile.ZipFile(Path(temp)/"g.zip") as z:
                result=a2a._chunked_member_scan(z,z.infolist()[0],dataset_id="d1namo",seed=0,delimiter=",",has_header=True)
            counts=result["sampled_categorical_values"]["Type"]
            self.assertEqual(set(counts),{"cgm","manual"})
            self.assertEqual(sum(v["value"] for v in counts.values()),2)
            self.assertTrue(result["sampled_timestamp_summary"]["monotonic"]["value"])

    def test_glucose_metrics_count_duplicates_gaps_and_nonnumeric_by_type(self):
        headers=["Date","Time","Glucose","Type"]
        values=np.asarray([["2020-01-01","00:00","100","cgm"],
                           ["2020-01-01","00:00","bad","cgm"],
                           ["2020-01-01","00:01","101","cgm"],
                           ["2020-01-01","00:20","110","manual"]],dtype=object)
        summary={"parse_format":"%Y-%m-%d %H:%M"}
        result=a2a._sampled_glucose_metrics(headers,values,summary,"sampled(1/1)",None)
        self.assertEqual(result["duplicate_timestamp_count"],{"value":1,"depth":"sampled(1/1)"})
        self.assertEqual(result["sampled_gap_count"],{"value":1,"depth":"sampled(1/1)"})
        self.assertEqual(result["non_numeric_glucose_token_count"],{"value":1,"depth":"sampled(1/1)"})
        self.assertEqual({k:v["value"] for k,v in result["measurement_type_counts"].items()},{"cgm":3,"manual":1})

    def test_gap_fixture_distinguishes_overlap_from_bearing_duration(self):
        rows=2*3600
        overlap=2.0
        bearing=a2e.data_bearing_hours(rows,4)
        self.assertEqual(bearing,0.5)
        self.assertEqual(a2e.interval_minus_data_bearing(overlap,rows,4),1.5)

    def test_deterministic_chunk_selection(self):
        first=a2a._selected_chunks("d1namo","member.csv",17,9_000_000)
        second=a2a._selected_chunks("d1namo","member.csv",17,9_000_000)
        self.assertEqual(first,second)

    def test_identical_fixture_scan_outputs(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"deterministic.zip"
            with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as z:
                z.writestr("s.csv","time,value\n"+"".join(f"{i/4:.3f},{i}\n" for i in range(5000)))
            outputs=[]
            for _ in range(2):
                with zipfile.ZipFile(path) as z:
                    outputs.append(a2a._chunked_member_scan(z,z.infolist()[0],dataset_id="d1namo",seed=9,delimiter=",",has_header=True))
            self.assertEqual(json.dumps(outputs[0],sort_keys=True),json.dumps(outputs[1],sort_keys=True))

    def test_resumability_and_fault_isolation_helpers(self):
        # A valid done marker is reusable; a failed job is returned without blocking a second result.
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); raw=root/"raw"; raw.mkdir(); out=root/"out"; out.mkdir()
            report=out/"OK.json"; marker=out/"OK.done.json"
            report.write_text(json.dumps({"dataset_id":"ok","status":"complete"}))
            marker.write_text(json.dumps({"dataset_manifest_hash":"h","audit_code_version":"v"}))
            self.assertTrue(a2a._valid_done(marker,report,"h","v"))
            results,skipped=a2a.execute_resumable([("ok","h"),("bad","b")],
                lambda ds: (_ for _ in ()).throw(RuntimeError("fixture failure")) if ds=="bad" else {"dataset_id":ds,"status":"complete"},
                out,raw,workers=1,filename_by_dataset={"ok":"OK","bad":"BAD"},code_version="v")
            self.assertEqual(skipped,["ok"])
            self.assertEqual(len(results),2)
            self.assertTrue((out/"BAD.json").is_file())


if __name__=="__main__":
    unittest.main()
