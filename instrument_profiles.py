"""Offline-only instrument simulation and passive NMEA equipment inference."""
from dataclasses import dataclass
import math
from nmea_core import frame, inspect_sentence

@dataclass(frozen=True)
class Field:
    name: str
    label: str
    default: float
    low: float
    high: float

@dataclass(frozen=True)
class Profile:
    talker: str
    sentences: tuple
    fields: tuple

# All profiles generate synthetic offline data, never control signals.
PROFILES = {
    "Gyro / true heading": Profile("HE", ("HDT","THS"), (
        Field("heading","True heading (deg)",123.4,0,359.9),)),
    "Magnetic compass": Profile("HC",("HDM","HDG"),(
        Field("heading","Magnetic heading (deg)",120,0,359.9),
        Field("deviation","Deviation (deg; E positive)",1,-180,180),
        Field("variation","Variation (deg; E positive)",2,-180,180))),
    "Speed log": Profile("VW",("VHW","VLW"),(
        Field("true","True heading (deg)",123,0,359.9),
        Field("magnetic","Magnetic heading (deg)",120,0,359.9),
        Field("stw","Speed through water (kn)",4.2,0,100),
        Field("total","Total distance (NM)",1000,0,10000000),
        Field("trip","Trip distance (NM)",12.5,0,10000000))),
    "Echo sounder": Profile("SD",("DPT","DBT"),(
        Field("depth","Depth below transducer (m)",25,0,12000),
        Field("offset","Transducer offset (m)",0,-50,50))),
    "Wind instrument": Profile("WI",("MWV","MWD"),(
        Field("relative","Relative wind angle (deg)",40,0,359.9),
        Field("speed","Relative wind speed (kn)",12,0,200),
        Field("true","True wind direction (deg)",210,0,359.9),
        Field("magnetic","Magnetic wind direction (deg)",207,0,359.9),
        Field("true_speed","True wind speed (kn)",15,0,200))),
    "Rate-of-turn indicator": Profile("TI",("ROT",),(
        Field("rate","Rate of turn (deg/min)",2.5,-720,720),)),
    "Rudder angle indicator": Profile("II",("RSA",),(
        Field("starboard","Starboard rudder (deg)",5,-90,90),
        Field("port","Port rudder (deg)",5,-90,90))),
    "Water temperature": Profile("YX",("MTW",),(
        Field("temperature","Water temperature (deg C)",18,-5,60),)),
    "Weather / environmental sensors": Profile("WI",("XDR",),(
        Field("air","Air temperature (deg C)",20,-80,70),
        Field("pressure","Atmospheric pressure (hPa)",1013.2,800,1100),
        Field("humidity","Relative humidity (%)",65,0,100))),
    "Motion / attitude sensors": Profile("II",("XDR",),(
        Field("roll","Roll (deg)",1.5,-180,180),
        Field("pitch","Pitch (deg)",-0.8,-90,90),
        Field("heave","Heave (m)",0.2,-50,50))),
    "Tidal current": Profile("II",("VDR",),(
        Field("true","True set direction (deg)",90,0,359.9),
        Field("magnetic","Magnetic set direction (deg)",87,0,359.9),
        Field("speed","Drift (kn)",1.2,0,30))),
}

def f(value):
    return f"{value:.1f}"

def instrument_sentences(profile_name, values, enabled=None):
    """Synthesize instrument frames for offline visualization only."""
    p=PROFILES[profile_name]
    fields={}
    for spec in p.fields:
        val=float(values[spec.name])
        if not math.isfinite(val) or not spec.low<=val<=spec.high:
            raise ValueError(f"{spec.label}: enter {spec.low} to {spec.high}.")
        fields[spec.name]=val
    v=fields
    if profile_name=="Gyro / true heading":
        records={"HDT":[f(v["heading"]),"T"],"THS":[f(v["heading"]),"V"]}
    elif profile_name=="Magnetic compass":
        records={"HDM":[f(v["heading"]),"M"],"HDG":[f(v["heading"]),f(abs(v["deviation"])),"E" if v["deviation"]>=0 else "W",f(abs(v["variation"])),"E" if v["variation"]>=0 else "W"]}
    elif profile_name=="Speed log":
        records={"VHW":[f(v["true"]),"T",f(v["magnetic"]),"M",f(v["stw"]),"N",f(v["stw"]*1.852),"K"],"VLW":[f(v["total"]),"N",f(v["trip"]),"N"]}
    elif profile_name=="Echo sounder":
        records={"DPT":[f(v["depth"]),f(v["offset"])],"DBT":[f(v["depth"]/0.3048),"f",f(v["depth"]),"M",f(v["depth"]/1.8288),"F"]}
    elif profile_name=="Wind instrument":
        records={"MWV":[f(v["relative"]),"R",f(v["speed"]),"N","V"],"MWD":[f(v["true"]),"T",f(v["magnetic"]),"M",f(v["true_speed"]),"N",f(v["true_speed"]*0.514444),"M"]}
    elif profile_name=="Rate-of-turn indicator":
        records={"ROT":[f(v["rate"]),"V"]}
    elif profile_name=="Rudder angle indicator":
        records={"RSA":[f(v["starboard"]),"V",f(v["port"]),"V"]}
    elif profile_name=="Water temperature":
        records={"MTW":[f(v["temperature"]),"C"]}
    elif profile_name=="Weather / environmental sensors":
        records={"XDR":["C",f(v["air"]),"C","AIR","P",f(v["pressure"]/1000),"B","BARO","H",f(v["humidity"]),"P","HUM"]}
        # pressure retains thousandths of bar (0.001 bar = 1 hPa).
        records["XDR"][5]=f"{v['pressure']/1000:.3f}"
    elif profile_name=="Motion / attitude sensors":
        records={"XDR":["A",f(v["roll"]),"D","ROLL","A",f(v["pitch"]),"D","PITCH","D",f(v["heave"]),"M","HEAVE"]}
    else:
        records={"VDR":[f(v["true"]),"T",f(v["magnetic"]),"M",f(v["speed"]),"N"]}
    enabled=tuple(p.sentences if enabled is None else enabled)
    if not enabled or any(s not in p.sentences for s in enabled):
        raise ValueError("Select at least one supported sentence.")
    return [frame([p.talker+s,*records[s]]) for s in p.sentences if s in enabled]

# Classify data type, not a physical equipment serial number.
GROUPS = {
    "GNSS / position data": "GGA GNS RMC GLL GSA GSV VTG GST GBS DTM GRS GFA GRS",
    "Heading / compass data": "HDT HDG HDM THS HPR HCR",
    "Speed log / distance data": "VHW VBW VLW",
    "Echo sounder / depth data": "DPT DBT DBS DBK",
    "Wind / meteorological data": "MWV MWD VWR VWT MDA MMB MTA",
    "Rate-of-turn data": "ROT",
    "Rudder / steering feedback": "RSA HTD HSC",
    "Autopilot / route navigation": "APB RMB BWC BWR XTE BOD BWW AAM WPL RTE HTC",
    "AIS data": "VDM VDO ABK ABM BBM ACA ACS AIR",
    "Radar / target tracking": "TTM TLL TTD RSD OSD TLB",
    "Temperature / transducer data": "MTW XDR",
    "Current data": "VDR CUR",
    "Time / date data": "ZDA",
    "Alerts / status / supervision": "ALR ALC ALF ARC ACN HBT EVE TXT",
    "DSC / radio data": "DSC DSE",
    "Propulsion / machinery data": "RPM",
}
BY_SENTENCE={s:g for g,ss in GROUPS.items() for s in ss.split()}
TALKER={
    "GP":"GPS","GN":"Combined GNSS","GL":"GLONASS","GA":"Galileo","GB":"BeiDou","BD":"BeiDou","GQ":"QZSS",
    "HE":"North-seeking gyro","HC":"Magnetic compass","HN":"Non-north-seeking gyro",
    "SD":"Depth sounder","WI":"Weather instrument","VW":"Water-speed log","VD":"Doppler speed log","VM":"Magnetic speed log",
    "TI":"Turn indicator","RA":"Radar talker","AI":"AIS","AP":"Autopilot","EC":"Electronic chart system","II":"Integrated instrumentation","IN":"Integrated navigation","YX":"Transducer","AG":"Autopilot general","CD":"DSC radio","HC":"Magnetic compass"
}

def identify_sentence(raw):
    """Return checksum verified inference. Unrecognized or corrupt data do not identify equipment."""
    verdict, old=inspect_sentence(raw)
    if verdict!="OK":
        return {"valid":False,"talker":"—","sentence":"—","category":"Unverified data","hint":old,"detail":old,"status":verdict}
    body=raw.strip()[1:].rsplit("*",1)[0]
    parts=body.split(",")
    header=parts[0]
    if header.startswith("P"):
        return {"valid":True,"talker":"P","sentence":header[:20],"category":"Proprietary data","hint":"Vendor-specific; see manufacturer manual","detail":"Proprietary sentence","status":verdict}
    if len(header)!=5 or not header.isascii() or not header.isalnum():
        return {"valid":True,"talker":"—","sentence":header[:20],"category":"Unknown format","hint":"Not a standard talker + formatter header","detail":"Raw data only","status":verdict}
    talker=header[:2]; kind=header[2:]
    category=BY_SENTENCE.get(kind,"Unclassified NMEA data")
    hint=TALKER.get(talker,"Unknown / nonstandard talker")
    # Prefer actual formatter over talker inference; e.g., radar may send any integrated data.
    detail=old
    try:
        if kind in ("HDT","HDM","THS"): detail=f"{kind}: heading {parts[1]} deg; {parts[2]}"
        elif kind=="HDG": detail=f"HDG: heading {parts[1]} deg"
        elif kind=="DPT": detail=f"DPT: depth {parts[1]} m; offset {parts[2]} m"
        elif kind=="DBT": detail=f"DBT: depth {parts[3]} m"
        elif kind=="VHW": detail=f"VHW: STW {parts[5]} kn"
        elif kind=="VLW": detail=f"VLW: total {parts[1]} NM; trip {parts[3]} NM"
        elif kind=="MWV": detail=f"MWV: angle {parts[1]} deg {parts[2]}; speed {parts[3]} {parts[4]}; status {parts[5]}"
        elif kind=="MWD": detail=f"MWD: direction {parts[1]} deg T; speed {parts[5]} kn"
        elif kind=="ROT": detail=f"ROT: {parts[1]} deg/min; status {parts[2]}"
        elif kind=="RSA": detail=f"RSA: starboard {parts[1]} deg ({parts[2]}); port {parts[3]} deg ({parts[4]})"
        elif kind=="MTW": detail=f"MTW: {parts[1]} deg C"
        elif kind=="XDR": detail=f"XDR: {max(0,(len(parts)-1)//4)} transducer group(s)"
        elif kind=="VDR": detail=f"VDR: set {parts[1]} deg T; drift {parts[5]} kn"
        elif kind in ("VDM","VDO"): detail=f"{kind}: AIS fragment {parts[2]}/{parts[1]}; channel {parts[4] or 'unspecified'}"
    except IndexError:
        detail=f"{kind}: incomplete fields"
    return {"valid":True,"talker":talker,"sentence":kind,"category":category,"hint":hint,"detail":detail,"status":verdict}
