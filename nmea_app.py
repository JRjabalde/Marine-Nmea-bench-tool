"""Marine NMEA 0183 bench tool. Windows-friendly Tkinter GUI."""
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from datetime import datetime, timezone
import time
from pathlib import Path
import os
import math
import shutil
from nmea_core import TestData, SENTENCES, SCENARIOS, make_sentences, inspect_sentence
from instrument_profiles import PROFILES, instrument_sentences, identify_sentence

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    serial = None
    list_ports = None

TITLE = "JR Jabalde Marine NMEA Bench Tool"
BLUE = "#131a2b"
BG = "#eaf0f5"
INK = "#203444"

class App:
    def __init__(self, root):
        self.root = root
        root.title(TITLE)
        root.geometry("1110x800")
        root.minsize(970, 720)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.ser = None
        self.mode = "idle"
        self.timer_id = None
        self.deadline = 0
        self.next_epoch = 0
        self.rx_buffer = b""
        self.total = 0
        self.test_controls = []
        self.instrument_controls = []
        self.detected = {}
        self.record_dir = None
        self.status = tk.StringVar(value="IDLE  |  No serial port open")
        self.count = tk.StringVar(value="0 sentences")
        self.rx_status = tk.StringVar(value="No data received")
        self.time_text = tk.StringVar()
        self.setup_styles()
        self.build()
        self.refresh_ports()
        self.show_preview()
        self.set_state()
        self.clock()

    def setup_styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10), background=BG, foreground=INK)
        style.configure("TFrame", background=BG)
        style.configure("Pane.TFrame", background="white")
        style.configure("TLabelframe", background=BG, padding=10)
        style.configure("TLabelframe.Label", font=("Segoe UI Semibold", 10), foreground=BLUE)
        style.configure("TLabel", background=BG)
        style.configure("TCheckbutton", background=BG)
        style.configure("TButton", padding=(10,6))
        style.configure("Primary.TButton", background="#176f86", foreground="white", font=("Segoe UI Semibold",10))
        style.map("Primary.TButton", background=[("disabled","#b0bfc9"),("active","#125a70")])
        style.configure("Stop.TButton", background="#a1333d", foreground="white", font=("Segoe UI Semibold",10))
        style.map("Stop.TButton", background=[("disabled","#c1c6cb"),("active","#7e2630")])
        style.configure("TNotebook.Tab", padding=(18,9), font=("Segoe UI Semibold",10))

    def build(self):
        banner = tk.Frame(self.root,bg=BLUE, padx=16,pady=9)
        banner.pack(fill="x")
        self.logo_label=tk.Label(banner,bg=BLUE,fg="white",text="JR",font=("Segoe UI Semibold",20))
        self.logo_label.pack(side="left",padx=(0,12))
        title_box=tk.Frame(banner,bg=BLUE)
        title_box.pack(side="left",fill="both",expand=True)
        tk.Label(title_box,text=TITLE,bg=BLUE,fg="white",
                 font=("Segoe UI Semibold",19)).pack(anchor="w")
        tk.Label(title_box,text="NMEA 0183  |  Marine instrument simulator & passive signal diagnostics",
                 bg=BLUE,fg="#d2dfef",font=("Segoe UI",10)).pack(anchor="w")
        right=tk.Frame(banner,bg=BLUE)
        right.pack(side="right",anchor="e")
        tk.Label(right,textvariable=self.time_text,bg=BLUE,fg="#f8c13a",
                 font=("Consolas",10)).pack(anchor="e")
        ttk.Button(right,text="Change logo",command=self.choose_logo).pack(anchor="e",pady=(4,0))
        self.load_logo()
        warn = tk.Label(self.root,bg="#fff0d6",fg="#72460f",anchor="w",justify="left",
                        text="BENCH TEST ONLY — Never connect simulator TX to operational ECDIS, gyro, AIS, radar, DP or VDR.\nReceive monitoring requires an approved isolated monitoring output; do not interrupt live navigation wiring.",
                        padx=14,pady=8,font=("Segoe UI",10))
        warn.pack(fill="x")
        config = ttk.Frame(self.root,padding=(14,9))
        config.pack(fill="x")
        self.port = tk.StringVar()
        self.baud = tk.StringVar(value="4800")
        ttk.Label(config,text="COM port").grid(row=0,column=0,sticky="w")
        self.port_combo = ttk.Combobox(config,textvariable=self.port,state="readonly",width=14)
        self.port_combo.grid(row=1,column=0,padx=(0,8),sticky="w")
        self.refresh_button=ttk.Button(config,text="Refresh",command=self.refresh_ports)
        self.refresh_button.grid(row=1,column=1,padx=(0,18))
        ttk.Label(config,text="Baud rate").grid(row=0,column=2,sticky="w")
        self.baud_combo=ttk.Combobox(config,textvariable=self.baud,values=("4800","9600","19200","38400","57600","115200"),state="readonly",width=11)
        self.baud_combo.grid(row=1,column=2,padx=(0,15))
        ttk.Label(config,text="8N1  •  No flow control").grid(row=1,column=3,sticky="w")
        self.port_note=ttk.Label(config,text="")
        self.port_note.grid(row=1,column=4,sticky="e",padx=(8,0))
        config.columnconfigure(4,weight=1)
        tabs = ttk.Notebook(self.root)
        tabs.pack(fill="both",expand=True,padx=14,pady=(0,9))
        sim=ttk.Frame(tabs,padding=10)
        instruments=ttk.Frame(tabs,padding=10)
        monitor=ttk.Frame(tabs,padding=10)
        tabs.add(sim,text="GPS / GNSS simulator")
        tabs.add(instruments,text="Instrument simulator")
        tabs.add(monitor,text="Receive & identify")
        self.tabs=tabs
        self.build_sim(sim)
        self.build_instruments(instruments)
        self.build_rx(monitor)
        footer=ttk.Frame(self.root,padding=(14,4,14,9))
        footer.pack(fill="x")
        self.status_lbl=tk.Label(footer,textvariable=self.status,bg="#d3e3ed",fg=BLUE,
                                 font=("Segoe UI Semibold",10),padx=12,pady=7,anchor="w")
        self.status_lbl.pack(side="left",fill="x",expand=True)
        ttk.Label(footer,textvariable=self.count).pack(side="right",padx=(12,0))

    def build_sim(self, parent):
        top=ttk.Frame(parent)
        top.pack(fill="x")
        pos=ttk.LabelFrame(top,text="Test conditions")
        pos.pack(side="left",fill="both",expand=True,padx=(0,10))
        self.vars = {}
        for i,(label,key,default) in enumerate([
            ("Latitude (decimal °)","lat","0.000000"),("Longitude (decimal °)","lon","0.000000"),
            ("Speed over ground (kn)","sog","0.0"),("Course over ground (°T)","cog","0.0")]):
            col=i%2; row=(i//2)*2
            ttk.Label(pos,text=label).grid(row=row,column=col,sticky="w",padx=(0,14))
            var=tk.StringVar(value=default)
            self.vars[key]=var
            e=ttk.Entry(pos,textvariable=var,width=22)
            e.grid(row=row+1,column=col,sticky="ew",pady=(2,7),padx=(0,14))
            self.test_controls.append((e, "normal"))
            pos.columnconfigure(col,weight=1)
        ttk.Label(pos,text="Scenario").grid(row=4,column=0,sticky="w")
        self.scenario=tk.StringVar(value=SCENARIOS[0])
        scenario_combo=ttk.Combobox(pos,textvariable=self.scenario,values=SCENARIOS,state="readonly",width=22)
        scenario_combo.grid(row=5,column=0,pady=(2,4),sticky="ew",padx=(0,14))
        self.test_controls.append((scenario_combo, "readonly"))
        ttk.Label(pos,text="Talker ID").grid(row=4,column=1,sticky="w")
        self.talker=tk.StringVar(value="GP")
        talker_combo=ttk.Combobox(pos,textvariable=self.talker,values=("GP","GN"),state="readonly",width=15)
        talker_combo.grid(row=5,column=1,pady=(2,4),sticky="ew",padx=(0,14))
        self.test_controls.append((talker_combo, "readonly"))
        options=ttk.LabelFrame(top,text="NMEA sentences")
        options.pack(side="right",fill="both")
        self.enabled={}
        for i,(kind,desc) in enumerate(zip(SENTENCES,("Position / quality","Position / SOG / COG","Position / status","SOG / COG","UTC date and time"))):
            v=tk.BooleanVar(value=kind in ("GGA","RMC","GLL","VTG"))
            self.enabled[kind]=v
            check=ttk.Checkbutton(options,text=f"{kind}  —  {desc}",variable=v)
            check.grid(row=i,column=0,sticky="w",pady=2)
            self.test_controls.append((check,"normal"))
        ttk.Label(options,text="RMC/GLL status V; mode S/N.\nGGA quality 8/0. ZDA: offline only.",font=("Segoe UI",9),foreground="#526b7b").grid(row=5,column=0,sticky="w",pady=(4,0))
        controls=ttk.Frame(parent)
        controls.pack(fill="x",pady=8)
        self.preview_button=ttk.Button(controls,text="Refresh preview",command=self.show_preview)
        self.preview_button.pack(side="left")
        self.offline_button=ttk.Button(controls,text="Run offline",command=self.run_offline,style="Primary.TButton")
        self.offline_button.pack(side="left",padx=5)
        self.tx_button=ttk.Button(controls,text="Start bench TX",command=self.start_tx)
        self.tx_button.pack(side="left",padx=5)
        self.stop_button=ttk.Button(controls,text="STOP",command=self.stop,style="Stop.TButton")
        self.stop_button.pack(side="left",padx=5)
        self.rate=tk.StringVar(value="1")
        ttk.Label(controls,text="Rate (Hz)").pack(side="left",padx=(13,4))
        rate_combo=ttk.Combobox(controls,textvariable=self.rate,values=("0.5","1","2"),state="readonly",width=5)
        rate_combo.pack(side="left")
        self.test_controls.append((rate_combo,"readonly"))
        ttk.Label(controls,text="TX auto-stop: 60 s",foreground="#79500e").pack(side="right")
        ttk.Label(parent,text="Sentence preview / activity log",font=("Segoe UI Semibold",10)).pack(anchor="w")
        self.sim_log=self.make_log(parent)
        log_bar=ttk.Frame(parent)
        log_bar.pack(fill="x",pady=(5,0))
        ttk.Button(log_bar,text="Save activity log",command=lambda:self.save_log(self.sim_log)).pack(side="right")
        ttk.Button(log_bar,text="Clear",command=lambda:self.clear_log(self.sim_log)).pack(side="right",padx=6)
        ttk.Label(log_bar,text="All position data are synthetic; output is not a GPS fix.",foreground="#526b7b").pack(side="left")

    def logo_folder(self):
        return Path(os.environ.get("APPDATA",str(Path.home()))) / "JR_Jabalde_NMEA"

    def load_logo(self,path=None):
        default=Path(__file__).resolve().with_name("JR_Jabalde_logo.png")
        custom=self.logo_folder()/"custom_logo.png"
        source=Path(path) if path else custom if custom.exists() else default
        try:
            img=tk.PhotoImage(file=str(source))
            # Preserve the logo proportions; retain source reference for Tk.
            scale=max(1,math.ceil(max(img.width()/82,img.height()/72)))
            self.logo_original=img
            self.logo_img=img.subsample(scale,scale) if scale>1 else img
            self.logo_label.configure(image=self.logo_img,text="")
            self.root.iconphoto(True,self.logo_img)
        except (OSError,tk.TclError):
            if source!=default and default.exists():
                self.load_logo(default)
            else:
                self.logo_label.configure(text="JR",image="")

    def choose_logo(self):
        p=filedialog.askopenfilename(title="Choose your logo (PNG)",filetypes=[("PNG image","*.png")])
        if not p:return
        try:
            test=tk.PhotoImage(file=p)
            if test.width()<1 or test.height()<1:raise ValueError("Empty image.")
            folder=self.logo_folder()
            folder.mkdir(parents=True,exist_ok=True)
            dest=folder/"custom_logo.png"
            if Path(p).resolve()!=dest.resolve():shutil.copyfile(p,dest)
            self.load_logo(dest)
        except (OSError,tk.TclError,ValueError) as e:
            messagebox.showerror("Logo not loaded",str(e))

    def build_instruments(self,parent):
        top=ttk.LabelFrame(parent,text="Marine instrument profiles — offline only")
        top.pack(fill="x")
        self.profile=tk.StringVar(value=next(iter(PROFILES)))
        ttk.Label(top,text="Equipment profile").grid(row=0,column=0,sticky="w")
        self.profile_combo=ttk.Combobox(top,textvariable=self.profile,values=tuple(PROFILES),state="readonly",width=34)
        self.profile_combo.grid(row=1,column=0,padx=(0,14),sticky="w")
        self.profile_combo.bind("<<ComboboxSelected>>",lambda _e:self.update_profile())
        ttk.Label(top,text="Update rate (Hz)").grid(row=0,column=1,sticky="w")
        self.inst_rate=tk.StringVar(value="1")
        self.inst_rate_combo=ttk.Combobox(top,textvariable=self.inst_rate,values=("0.5","1","2"),state="readonly",width=10)
        self.inst_rate_combo.grid(row=1,column=1,sticky="w")
        self.profile_frame=ttk.Frame(top,padding=(0,8))
        self.profile_frame.grid(row=2,column=0,columnspan=3,sticky="ew")
        self.profile_types=ttk.Frame(top)
        self.profile_types.grid(row=3,column=0,columnspan=3,sticky="ew")
        self.update_profile()
        buttons=ttk.Frame(parent)
        buttons.pack(fill="x",pady=8)
        self.inst_preview=ttk.Button(buttons,text="Preview sentences",command=self.preview_instruments)
        self.inst_preview.pack(side="left")
        self.inst_start=ttk.Button(buttons,text="Run offline simulation",command=self.run_instruments,style="Primary.TButton")
        self.inst_start.pack(side="left",padx=6)
        self.inst_stop=ttk.Button(buttons,text="STOP",command=self.stop,style="Stop.TButton")
        self.inst_stop.pack(side="left")
        ttk.Label(buttons,text="No serial transmit in this tab",foreground="#79500e").pack(side="right")
        ttk.Label(parent,text="Instrument sentence preview / activity log",font=("Segoe UI Semibold",10)).pack(anchor="w")
        self.inst_log=self.make_log(parent)
        bar=ttk.Frame(parent);bar.pack(fill="x",pady=5)
        ttk.Button(bar,text="Save activity log",command=lambda:self.save_log(self.inst_log)).pack(side="right")
        ttk.Button(bar,text="Clear",command=lambda:self.clear_log(self.inst_log)).pack(side="right",padx=6)
        ttk.Label(bar,text="Synthetic data for offline testing. Not a source of navigation or steering data.",foreground="#526b7b").pack(side="left")

    def update_profile(self):
        for frame in (self.profile_frame,self.profile_types):
            for child in frame.winfo_children():child.destroy()
        self.inst_vars={}
        self.inst_enabled={}
        self.instrument_controls=[]
        p=PROFILES[self.profile.get()]
        for i,spec in enumerate(p.fields):
            col=i%3;row=(i//3)*2
            ttk.Label(self.profile_frame,text=spec.label).grid(row=row,column=col,sticky="w",padx=(0,12))
            var=tk.StringVar(value=str(spec.default));self.inst_vars[spec.name]=var
            e=ttk.Entry(self.profile_frame,textvariable=var,width=24)
            e.grid(row=row+1,column=col,sticky="ew",padx=(0,12),pady=(2,6))
            self.profile_frame.columnconfigure(col,weight=1)
            self.instrument_controls.append((e,"normal"))
        ttk.Label(self.profile_types,text=f"Talker: {p.talker}  |  Sentences:").pack(side="left",padx=(0,8))
        for kind in p.sentences:
            var=tk.BooleanVar(value=True);self.inst_enabled[kind]=var
            check=ttk.Checkbutton(self.profile_types,text=kind,variable=var)
            check.pack(side="left",padx=4)
            self.instrument_controls.append((check,"normal"))

    def instrument_data(self):
        name=self.profile.get()
        values={k:float(v.get()) for k,v in self.inst_vars.items()}
        selected=tuple(k for k,v in self.inst_enabled.items() if v.get())
        rate=float(self.inst_rate.get())
        return name,values,selected,rate

    def preview_instruments(self):
        try:
            name,values,selected,_=self.instrument_data()
            wire=instrument_sentences(name,values,selected)
            self.append(self.inst_log,[self.stamp()+"  OFFLINE PREVIEW — "+name]+[x.rstrip("\r\n") for x in wire])
        except (KeyError,ValueError) as e:messagebox.showerror("Invalid instrument settings",str(e))

    def run_instruments(self):
        try:
            self.active_instrument=self.instrument_data()
            instrument_sentences(*self.active_instrument[:3])
        except (KeyError,ValueError) as e:
            messagebox.showerror("Invalid instrument settings",str(e));return
        self.mode="instrument"
        self.total=0;self.count.set("0 sentences")
        self.status.set("INSTRUMENT SIMULATOR  |  Offline only — no serial output")
        self.set_state()
        self.tick_instruments()

    def tick_instruments(self):
        if self.mode!="instrument":return
        try:
            name,values,selected,rate=self.active_instrument
            wire=instrument_sentences(name,values,selected)
            self.append(self.inst_log,[self.stamp()+"  OFFLINE — "+name]+[x.rstrip("\r\n") for x in wire])
            self.total+=len(wire);self.count.set(f"{self.total} sentences")
            self.timer_id=self.root.after(int(1000/rate),self.tick_instruments)
        except Exception as e:
            self.stop("Instrument simulation fault")
            messagebox.showerror("Simulation stopped",str(e))

    def build_rx(self, parent):
        row=ttk.Frame(parent)
        row.pack(fill="x",pady=(0,7))
        self.rx_button=ttk.Button(row,text="Start receive monitor",command=self.start_rx,style="Primary.TButton")
        self.rx_button.pack(side="left")
        self.rx_stop=ttk.Button(row,text="STOP",command=self.stop,style="Stop.TButton")
        self.rx_stop.pack(side="left",padx=6)
        ttk.Button(row,text="Save visible log",command=lambda:self.save_log(self.rx_log)).pack(side="right")
        ttk.Button(row,text="Clear",command=self.clear_receive).pack(side="right",padx=6)
        self.record_button=ttk.Button(row,text="Select daily log folder",command=self.select_record_folder)
        self.record_button.pack(side="left",padx=6)
        self.rec_text=tk.StringVar(value="Daily recording: OFF")
        ttk.Label(parent,textvariable=self.rec_text,foreground="#526b7b").pack(anchor="w",pady=(0,4))
        tk.Label(parent,textvariable=self.rx_status,bg="#dbe8f0",fg=BLUE,padx=10,pady=8,anchor="w",font=("Segoe UI Semibold",10)).pack(fill="x",pady=(0,6))
        detected=ttk.LabelFrame(parent,text="Equipment detection — inferred from checksum-verified messages")
        detected.pack(fill="x",pady=(0,6))
        self.detection_tree=ttk.Treeview(detected,columns=("category","talker","sentence","count","last"),show="headings",height=4)
        for key,label,width in (("category","Likely data / equipment type",260),("talker","Talker ID / hint",220),("sentence","Sentence",90),("count","Count",75),("last","Last seen (UTC)",125)):
            self.detection_tree.heading(key,text=label)
            self.detection_tree.column(key,width=width,minwidth=60,stretch=True,anchor="w")
        scroll=ttk.Scrollbar(detected,orient="vertical",command=self.detection_tree.yview)
        self.detection_tree.configure(yscrollcommand=scroll.set)
        self.detection_tree.pack(side="left",fill="both",expand=True);scroll.pack(side="right",fill="y")
        ttk.Label(parent,text="Raw incoming NMEA data",font=("Segoe UI Semibold",10)).pack(anchor="w")
        self.rx_log=self.make_log(parent)
        ttk.Label(parent,text="Type is inferred, not a confirmed manufacturer/model; multiple instruments may share a talker ID.",foreground="#526b7b").pack(anchor="w",pady=4)

    def update_detection(self,info):
        if not info["valid"]:return
        key=(info["talker"],info["sentence"],info["category"])
        old=self.detected.get(key)
        count=old[0]+1 if old else 1
        values=(info["category"],info["talker"]+" — "+info["hint"],info["sentence"],count,self.stamp())
        if old:
            iid=old[1]
            self.detection_tree.item(iid,values=values)
        else:
            if len(self.detected)>=512:return
            iid=self.detection_tree.insert("","end",values=values)
        self.detected[key]=(count,iid)

    def clear_receive(self):
        self.clear_log(self.rx_log)
        for iid in self.detection_tree.get_children():self.detection_tree.delete(iid)
        self.detected.clear()

    def select_record_folder(self):
        if self.record_dir is not None:
            self.record_dir=None
            self.rec_text.set("Daily recording: OFF")
            self.record_button.configure(text="Select daily log folder")
            return
        folder=filedialog.askdirectory(title="Choose folder for daily receive log")
        if folder:
            self.record_dir=Path(folder)
            self.rec_text.set("Daily recording: ON — "+str(folder))
            self.record_button.configure(text="Disable daily logging")

    def record_rx(self,lines):
        if not self.record_dir:return
        try:
            date=datetime.now(timezone.utc).strftime("%Y-%m-%d")
            filename=self.record_dir/f"NMEA_RX_{date}.log"
            with filename.open("a",encoding="utf-8") as file:
                file.write("\n".join(lines)+"\n")
        except OSError as e:
            self.record_dir=None
            self.rec_text.set("Daily recording stopped: file write failed")
            self.record_button.configure(text="Select daily log folder")
            messagebox.showerror("Daily log write failed",str(e))

    def make_log(self,parent):
        frame=ttk.Frame(parent)
        frame.pack(fill="both",expand=True)
        txt=tk.Text(frame,bg="#132536",fg="#d3e9e9",insertbackground="white",font=("Consolas",10),
                    wrap="none",height=9,padx=9,pady=8,relief="flat",state="disabled")
        bar=ttk.Scrollbar(frame,orient="vertical",command=txt.yview)
        h=ttk.Scrollbar(frame,orient="horizontal",command=txt.xview)
        txt.configure(yscrollcommand=bar.set,xscrollcommand=h.set)
        txt.grid(row=0,column=0,sticky="nsew")
        bar.grid(row=0,column=1,sticky="ns")
        h.grid(row=1,column=0,sticky="ew")
        frame.rowconfigure(0,weight=1);frame.columnconfigure(0,weight=1)
        return txt

    def append(self,widget,lines):
        widget.configure(state="normal")
        widget.insert("end","\n".join(lines)+"\n")
        count=int(widget.index("end-1c").split(".")[0])
        if count>3000:
            widget.delete("1.0",f"{count-2500}.0")
        widget.see("end")
        widget.configure(state="disabled")

    def clear_log(self,widget):
        widget.configure(state="normal")
        widget.delete("1.0","end")
        widget.configure(state="disabled")

    def save_log(self,widget):
        name=filedialog.asksaveasfilename(defaultextension=".txt",filetypes=[("Text log","*.txt")],
                initialfile="NMEA_activity_"+datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")+".txt")
        if name:
            try:
                Path(name).write_text(widget.get("1.0","end-1c"),encoding="utf-8")
            except OSError as e:
                messagebox.showerror("Save failed",str(e))

    def refresh_ports(self):
        try:
            ports=[] if list_ports is None else sorted(p.device for p in list_ports.comports())
        except OSError as e:
            messagebox.showwarning("Serial ports", f"Port scan failed: {e}")
            ports=[]
        current=self.port.get()
        self.port_combo["values"]=ports
        if current not in ports:
            self.port.set(ports[0] if ports else "")
        self.port_note.configure(text=("pySerial not installed — offline mode" if serial is None else f"{len(ports)} serial port(s)"))
        if hasattr(self,"tx_button"):
            self.set_state()

    def data(self):
        selected=tuple(k for k,v in self.enabled.items() if v.get())
        if not selected:
            raise ValueError("Select at least one sentence.")
        d=TestData(**{k:float(v.get()) for k,v in self.vars.items()},
                   talker=self.talker.get(),scenario=self.scenario.get())
        d.validate()
        rate=float(self.rate.get())
        wire=make_sentences(d,selected)
        # 8N1 needs ten serial bits per byte. Reserve margin for scheduling.
        bits=sum(len(s.encode("ascii")) for s in wire)*10*rate
        if bits>int(self.baud.get())*0.80:
            raise ValueError("Selected sentences/rate exceed 80% of serial capacity. Reduce rate or select a suitable baud.")
        return d,selected,rate

    def show_preview(self):
        try:
            d,s,_=self.data()
            wire=make_sentences(d,s)
            self.append(self.sim_log, [self.stamp()+"  PREVIEW "+d.scenario]+
                [x.rstrip("\r\n") for x in wire] if wire else [self.stamp()+"  PREVIEW — silence"])
        except (ValueError,TypeError) as e:
            messagebox.showerror("Invalid test settings",str(e))

    @staticmethod
    def stamp():
        return datetime.now(timezone.utc).strftime("%H:%M:%S UTC")

    def set_state(self):
        busy=self.mode!="idle"
        for control, ready_state in self.test_controls+self.instrument_controls:
            control.configure(state="disabled" if busy else ready_state)
        for b in (self.preview_button,self.offline_button,self.refresh_button,self.inst_preview,self.inst_start):
            b.configure(state="disabled" if busy else "normal")
        self.profile_combo.configure(state="disabled" if busy else "readonly")
        self.inst_rate_combo.configure(state="disabled" if busy else "readonly")
        self.inst_stop.configure(state="normal" if busy else "disabled")
        self.port_combo.configure(state="disabled" if busy else "readonly")
        self.baud_combo.configure(state="disabled" if busy else "readonly")
        hw=serial is not None and bool(self.port.get()) and not busy
        self.tx_button.configure(state="normal" if hw else "disabled")
        self.rx_button.configure(state="normal" if hw else "disabled")
        self.stop_button.configure(state="normal" if busy else "disabled")
        self.rx_stop.configure(state="normal" if busy else "disabled")

    def open_port(self):
        # Dedicated port. No RTS/CTS or XON/XOFF. Physical RS-422 mode is set on adapter.
        return serial.Serial(port=self.port.get(),baudrate=int(self.baud.get()),
                             bytesize=serial.EIGHTBITS,parity=serial.PARITY_NONE,
                             stopbits=serial.STOPBITS_ONE,timeout=0,write_timeout=0.5,
                             xonxoff=False,rtscts=False,dsrdtr=False)

    def run_offline(self):
        try:
            self.active=self.data()
        except ValueError as e:
            messagebox.showerror("Invalid test settings",str(e));return
        self.mode="offline"
        self.total=0
        self.count.set("0 sentences")
        self.status.set("OFFLINE RUN  |  No physical output")
        self.status_lbl.configure(bg="#d3e3ed")
        self.set_state()
        self.next_epoch=time.monotonic()
        self.tick_sim()

    def start_tx(self):
        try:
            self.active=self.data()
        except ValueError as e:
            messagebox.showerror("Invalid test settings",str(e));return
        if "ZDA" in self.active[1]:
            messagebox.showinfo("Offline only", "ZDA has no simulation marker and is available for offline preview only. Uncheck ZDA for bench TX.")
            return
        if self.active[0].scenario=="Signal interruption":
            messagebox.showinfo("No output","Signal interruption has no sentences. Run offline to preview this condition.")
            return
        if not messagebox.askyesno("Isolated bench circuit required",
            "Confirm that the receiving device is physically isolated from ALL operational navigation systems, "
            "including ECDIS, gyro, radar, AIS, DP and VDR.\n\n"
            "This sends simulator-marked or no-fix data only, for up to 60 seconds. "
            "It is not a GPS replacement. Do not use it to suppress bridge alarms.\n\n"
            "Have you verified physical isolation and authorized the test?"):
            return
        try:
            self.ser=self.open_port()
        except Exception as e:
            messagebox.showerror("Serial open failed",str(e));return
        self.mode="tx";self.total=0;self.count.set("0 sentences");self.deadline=time.monotonic()+60
        self.status_lbl.configure(bg="#ffd8a1")
        self.set_state()
        self.next_epoch=time.monotonic()
        self.tick_sim()

    def tick_sim(self):
        if self.mode not in ("tx","offline"):
            return
        try:
            now=time.monotonic()
            if self.mode=="tx" and now>=self.deadline:
                self.stop("60-second bench TX completed");return
            d,s,rate=self.active
            wire=make_sentences(d,s)
            if self.mode=="tx":
                if wire:
                    payload="".join(wire).encode("ascii")
                    sent=self.ser.write(payload)
                    if sent!=len(payload):
                        raise OSError("Incomplete serial transmission.")
                self.status.set(f"BENCH TX  |  {self.port.get()}  |  Stops in {max(0,int(self.deadline-time.monotonic()+0.99))} s")
            label="TX SIMULATION" if self.mode=="tx" else "OFFLINE"
            self.append(self.sim_log,[self.stamp()+"  "+label]+[x.rstrip("\r\n") for x in wire] if wire else [self.stamp()+"  OFFLINE — no signal"])
            self.total+=len(wire)
            self.count.set(f"{self.total} sentences")
            self.next_epoch+=1/rate
            now=time.monotonic()
            if self.next_epoch<now:
                self.next_epoch=now+1/rate
            delay=max(1,int((self.next_epoch-now)*1000))
            if self.mode=="tx":
                delay=min(delay,max(1,int((self.deadline-now)*1000)))
            self.timer_id=self.root.after(delay,self.tick_sim)
        except Exception as e:
            self.stop("Serial or simulation fault")
            messagebox.showerror("Test stopped",str(e))

    def start_rx(self):
        if not messagebox.askyesno("Receive-only test",
            "Confirm the converter is connected only to an approved isolated monitoring output. "
            "Do not disconnect operational inputs or connect converter TX wires. Continue?"):
            return
        try:
            self.ser=self.open_port()
        except Exception as e:
            messagebox.showerror("Serial open failed",str(e));return
        self.mode="rx";self.rx_buffer=b"";self.total=0;self.count.set("0 sentences");self.last_rx=time.monotonic();self.rx_gap=False
        self.record_rx([self.stamp()+"  RX monitoring started"])
        self.status.set(f"RX MONITOR  |  {self.port.get()}  |  No transmissions")
        self.status_lbl.configure(bg="#c9e6d9")
        self.rx_status.set("Waiting for data...")
        self.set_state()
        self.tick_rx()

    def tick_rx(self):
        if self.mode!="rx":
            return
        try:
            chunk=self.ser.read(8192)
            if chunk:
                if getattr(self,"rx_gap",False):
                    event=self.stamp()+"  RX BYTES RESUMED (not necessarily valid fix)"
                    self.append(self.rx_log,[event]);self.record_rx([event]);self.rx_gap=False
                self.last_rx=time.monotonic()
                self.rx_buffer+=chunk
                parts=self.rx_buffer.split(b"\n")
                self.rx_buffer=parts.pop()
                output=[]
                for raw in parts:
                    line=raw.decode("ascii",errors="replace").strip()
                    if not line: continue
                    info=identify_sentence(line)
                    status,detail=info["status"],info["detail"]
                    self.update_detection(info)
                    output.append(f"{self.stamp()}  {status:12}  {line}  |  {detail} | {info['category']}")
                    self.total+=1
                    self.rx_status.set(f"{status}  |  {detail}")
                if output:
                    self.append(self.rx_log,output)
                    self.record_rx(output)
                    self.count.set(f"{self.total} sentences")
                if len(self.rx_buffer)>8192:
                    event=self.stamp()+"  UNFRAMED — No line ending; buffer cleared"
                    self.append(self.rx_log,[event]);self.record_rx([event])
                    self.rx_buffer=b""
            elif time.monotonic()-self.last_rx>3:
                self.rx_status.set("No bytes received for >3 seconds — check actual source")
                if not getattr(self,"rx_gap",False):
                    event=self.stamp()+"  RX GAP: no bytes for >3 seconds"
                    self.append(self.rx_log,[event]);self.record_rx([event]);self.rx_gap=True
            self.timer_id=self.root.after(100,self.tick_rx)
        except Exception as e:
            self.stop("Receive fault")
            messagebox.showerror("Monitor stopped",str(e))

    def stop(self,reason="Stopped by operator"):
        if self.timer_id is not None:
            try:self.root.after_cancel(self.timer_id)
            except tk.TclError:pass
            self.timer_id=None
        previous=self.mode
        if self.ser is not None:
            try:
                if previous=="tx":
                    self.ser.reset_output_buffer()
                self.ser.close()
            except Exception:
                pass
            finally:self.ser=None
        self.mode="idle"
        self.status.set(f"IDLE  |  {reason}  |  Port closed")
        self.status_lbl.configure(bg="#d3e3ed")
        if previous in ("tx","offline"):
            self.append(self.sim_log,[self.stamp()+"  "+reason])
        elif previous=="instrument":
            self.append(self.inst_log,[self.stamp()+"  "+reason])
        elif previous=="rx":
            self.append(self.rx_log,[self.stamp()+"  "+reason])
            self.record_rx([self.stamp()+"  "+reason])
        self.set_state()

    def clock(self):
        self.time_text.set(datetime.now(timezone.utc).strftime("%Y-%m-%d  %H:%M:%S UTC"))
        self.root.after(1000,self.clock)

    def close(self):
        self.stop("Application closed")
        self.root.destroy()

if __name__=="__main__":
    root=tk.Tk()
    App(root)
    root.mainloop()
