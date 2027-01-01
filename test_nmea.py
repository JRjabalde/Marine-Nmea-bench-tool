import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import Mock, patch
from nmea_core import TestData, coordinate, checksum, frame, make_sentences, inspect_sentence, SENTENCES
from nmea_app import App
from instrument_profiles import PROFILES, instrument_sentences, identify_sentence
from pathlib import Path
from tempfile import TemporaryDirectory

NOW=datetime(2027,1,2,12,34,56,tzinfo=timezone.utc)

class CoreTests(unittest.TestCase):
    def test_known_checksum(self):
        self.assertEqual(checksum("GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,"),"47")
    def test_coordinate_format(self):
        self.assertEqual(coordinate(-12.345,True),("1220.7000","S"))
        self.assertEqual(coordinate(123.456,False),("12327.3600","E"))
        self.assertEqual(coordinate(89.999999999,True),("9000.0000","N"))
        self.assertEqual(coordinate(-179.999999999,False),("18000.0000","W"))
    def test_simulation_marks(self):
        lines=make_sentences(TestData(lat=12.345,lon=-123.456),now=NOW)
        self.assertEqual(len(lines),5)
        fields=[s.split("*")[0].split(",") for s in lines]
        self.assertEqual(fields[0][6],"8")
        self.assertEqual(fields[1][2],"V")
        self.assertEqual(fields[1][-1],"S")
        self.assertEqual(fields[2][-2:],["V","S"])
        self.assertEqual(fields[3][-1],"S")
        self.assertEqual(fields[4][1:5],["123456.00","02","01","2027"])
    def test_no_fix(self):
        lines=make_sentences(TestData(scenario="No fix"),now=NOW)
        gga,rmc,gll,vtg=[s.split("*")[0].split(",") for s in lines[:4]]
        self.assertEqual(gga[2:8],["","","","","0","00"])
        self.assertEqual(rmc[2:9],["V","","","","","",""])
        self.assertEqual(rmc[-1],"N")
        self.assertEqual(gll[-2:],["V","N"])
        self.assertEqual(vtg[-1],"N")
    def test_silence(self):
        self.assertEqual(make_sentences(TestData(scenario="Signal interruption"),now=NOW),[])
    def test_wire_and_checksums(self):
        for d in [TestData(lat=-90,lon=180,sog=100,cog=359.9999,talker="GN"),TestData(scenario="No fix")]:
            for line in make_sentences(d,now=NOW):
                self.assertTrue(line.endswith("\r\n"))
                self.assertLessEqual(len(line.encode("ascii")),82)
                self.assertEqual(inspect_sentence(line)[0],"OK")
    def test_clock_timezone(self):
        local=NOW.astimezone(timezone(timedelta(hours=8)))
        self.assertEqual(make_sentences(TestData(),["ZDA"],NOW),make_sentences(TestData(),["ZDA"],local))
    def test_input_validation(self):
        for d in [TestData(lat=91),TestData(lon=181),TestData(sog=-1),TestData(cog=360),TestData(lat=float("nan")),TestData(talker="XX")]:
            with self.assertRaises(ValueError): make_sentences(d,now=NOW)
    def test_checksum_diagnostics(self):
        self.assertEqual(inspect_sentence("$GPGGA,123519*00")[0],"BAD CHECKSUM")
        self.assertEqual(inspect_sentence("$GPGGA")[0],"NO CHECKSUM")
        self.assertEqual(inspect_sentence("noise")[0],"UNFRAMED")
    def test_subset(self):
        self.assertTrue(make_sentences(TestData(),["RMC"],NOW)[0].startswith("$GPRMC,"))
        with self.assertRaises(ValueError):make_sentences(TestData(),["HDT"],NOW)
    def test_course_wrap_rounding(self):
        self.assertIn(",0.0,T,",make_sentences(TestData(cog=359.9999),["VTG"],NOW)[0])

class ControllerTests(unittest.TestCase):
    def setUp(self):
        # No Tk display or physical serial hardware needed. Exercise transport controller with mocks.
        self.app=App.__new__(App)
        a=self.app
        a.status=Mock();a.root=Mock();a.count=Mock();a.status_lbl=Mock();a.set_state=Mock()
        a.sim_log=Mock();a.rx_log=Mock();a.port=Mock();a.port.get.return_value="COM_TEST"
        a.append=Mock();a.update_detection=Mock();a.record_rx=Mock();a.timer_id=None;a.next_epoch=100.0;a.deadline=160.0;a.total=0
        a.active=(TestData(),("GGA","RMC"),1)
        a.ser=Mock();a.ser.write.side_effect=lambda data:len(data)
    def test_serial_tx_only_simulator_marked(self):
        a=self.app;a.mode="tx"
        with patch("nmea_app.time.monotonic",return_value=100.0):
            a.tick_sim()
        payload=a.ser.write.call_args.args[0]
        self.assertIn(b",8,00,",payload)
        self.assertIn(b",V,",payload)
        self.assertIn(b",S*",payload)
        self.assertTrue(payload.endswith(b"\r\n"))
        a.root.after.assert_called_once()
    def test_timeout_closes_port(self):
        a=self.app;a.mode="tx";s=a.ser
        with patch("nmea_app.time.monotonic",return_value=160.0):
            a.tick_sim()
        s.write.assert_not_called();s.close.assert_called_once()
        self.assertEqual(a.mode,"idle")
        self.assertIsNone(a.ser)
    def test_offline_never_writes(self):
        a=self.app;a.mode="offline";s=a.ser
        with patch("nmea_app.time.monotonic",return_value=100.0):
            a.tick_sim()
        s.write.assert_not_called()
        self.assertEqual(a.total,2)
    def test_rx_never_writes(self):
        a=self.app;a.mode="rx";a.rx_buffer=b"";a.rx_status=Mock();a.last_rx=100.0
        a.ser.read.return_value=make_sentences(TestData(),["GGA"],NOW)[0].encode("ascii")
        with patch("nmea_app.time.monotonic",return_value=100.0):
            a.tick_rx()
        a.ser.write.assert_not_called()
        self.assertEqual(a.total,1)
class InstrumentTests(unittest.TestCase):
    def test_all_profiles_and_checksums(self):
        for name, profile in PROFILES.items():
            defaults={fld.name:fld.default for fld in profile.fields}
            sentences=instrument_sentences(name,defaults)
            self.assertEqual(len(sentences),len(profile.sentences))
            for line in sentences:
                self.assertTrue(line.endswith("\r\n"))
                self.assertLessEqual(len(line.encode("ascii")),82)
                self.assertTrue(identify_sentence(line)["valid"],name)
                self.assertNotEqual(identify_sentence(line)["category"],"Unclassified NMEA data")
    def test_detection_with_talker_inference(self):
        sample=frame(["HEHDT","123.4","T"])
        found=identify_sentence(sample)
        self.assertEqual(found["category"],"Heading / compass data")
        self.assertEqual(found["talker"],"HE")
        self.assertEqual(found["sentence"],"HDT")
    def test_mixed_talker_uses_formatter(self):
        found=identify_sentence(frame(["IIGGA","120000.00","","","","","0","00","","","M","","M","",""]))
        self.assertEqual(found["category"],"GNSS / position data")
        self.assertEqual(found["talker"],"II")
    def test_ais_detection_only(self):
        found=identify_sentence(frame(["AIVDM","1","1","","A","0","0"]).replace("$","!",1))
        self.assertEqual(found["category"],"AIS data")
        self.assertNotIn("AIS",PROFILES)
    def test_proprietary(self):
        self.assertEqual(identify_sentence(frame(["PTEST","abc"]))["category"],"Proprietary data")
    def test_bad_checksum_does_not_identify(self):
        result=identify_sentence("$HEHDT,123.4,T*00")
        self.assertFalse(result["valid"])
        self.assertEqual(result["category"],"Unverified data")
    def test_unknown_formatter(self):
        self.assertEqual(identify_sentence(frame(["ZZABC","1"]))["category"],"Unclassified NMEA data")
    def test_profile_input_validation(self):
        with self.assertRaises(ValueError):
            instrument_sentences("Gyro / true heading",{"heading":400})
        with self.assertRaises(ValueError):
            instrument_sentences("Gyro / true heading",{"heading":100},["APB"])
    def test_depth_conversion(self):
        wire=instrument_sentences("Echo sounder",{"depth":10,"offset":0})
        self.assertIn(",10.0,M,",wire[1])
    def test_status_fields(self):
        w=instrument_sentences("Rate-of-turn indicator",{"rate":2.5})[0]
        self.assertIn(",V*",w)
    def test_instrument_offline_no_write(self):
        a=App.__new__(App);a.mode="instrument";a.ser=Mock();a.root=Mock()
        a.active_instrument=("Echo sounder",{"depth":10,"offset":0},("DPT",),1)
        a.inst_log=Mock();a.append=Mock();a.count=Mock();a.total=0
        a.tick_instruments()
        a.ser.write.assert_not_called()
        self.assertEqual(a.total,1)
    def test_daily_record(self):
        a=App.__new__(App)
        with TemporaryDirectory() as d:
            a.record_dir=Path(d)
            a.record_rx(["12:00 UTC  CHECKSUM OK"])
            a.record_rx(["12:01 UTC  CHECKSUM OK"])
            logs=list(Path(d).glob("NMEA_RX_*.log"))
            self.assertEqual(len(logs),1)
            self.assertEqual(logs[0].read_text().count("CHECKSUM OK"),2)
    def test_detection_counts(self):
        a=App.__new__(App);a.detected={};a.detection_tree=Mock()
        a.detection_tree.insert.return_value="row1"
        info=identify_sentence(frame(["HEHDT","123.4","T"]))
        a.update_detection(info);a.update_detection(info)
        self.assertEqual(next(iter(a.detected.values())),(2,"row1"))
        a.detection_tree.insert.assert_called_once()
        a.detection_tree.item.assert_called_once()
if __name__=="__main__":
    unittest.main(verbosity=2)
