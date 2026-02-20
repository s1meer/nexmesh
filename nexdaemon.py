#!/usr/bin/env python3
"""NexMesh Daemon — Runs Telegram bot 24/7 with caffeinate."""
import json,os,signal,subprocess,sys,time
from pathlib import Path
NEXMESH_DIR=Path(__file__).parent.resolve()
HOME=Path.home()
PID_FILE=HOME/".nexmesh"/"daemon.pid"
LOG_FILE=HOME/".nexmesh"/"daemon.log"
PLIST_NAME="com.nexmesh.daemon"
PLIST_PATH=HOME/"Library"/"LaunchAgents"/f"{PLIST_NAME}.plist"
(HOME/".nexmesh").mkdir(parents=True,exist_ok=True)

def get_pid():
    if PID_FILE.exists():
        try:
            pid=int(PID_FILE.read_text().strip());os.kill(pid,0);return pid
        except:PID_FILE.unlink(missing_ok=True)
    return 0

def cmd_run():
    sys.path.insert(0,str(NEXMESH_DIR));sys.path.insert(0,str(NEXMESH_DIR/"home"))
    os.chdir(str(NEXMESH_DIR))
    from core.config import load_config
    from core.gateway import NexMeshGateway
    config=load_config()
    if not config.get("telegram_bot_token"):print("No token");sys.exit(1)
    print("🤖 NexMesh Daemon starting...")
    cafe=None
    try:cafe=subprocess.Popen(["caffeinate","-i","-s"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);print("  ☕ caffeinate active")
    except:pass
    gw=NexMeshGateway(config);gw._init_telegram()
    if not gw.telegram:print("❌ Bot failed");cafe and cafe.terminate();sys.exit(1)
    print("  ✅ Bot connected\n  Waiting for messages...")
    PID_FILE.write_text(str(os.getpid()))
    try:
        while True:time.sleep(1)
    except KeyboardInterrupt:print("\n🛑 Stopping...")
    finally:PID_FILE.unlink(missing_ok=True);gw.telegram and gw.telegram.stop();cafe and cafe.terminate()

def cmd_start():
    if get_pid():print("Already running");return
    vpy=NEXMESH_DIR/"venv"/"bin"/"python3"
    py=str(vpy) if vpy.exists() else sys.executable
    log=open(str(LOG_FILE),"a");log.write(f"\n--- Start {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n");log.flush()
    p=subprocess.Popen(["caffeinate","-i","-s",py,str(NEXMESH_DIR/"nexdaemon.py"),"run"],stdout=log,stderr=log,start_new_session=True,cwd=str(NEXMESH_DIR))
    time.sleep(2)
    if p.poll() is None:PID_FILE.write_text(str(p.pid));print(f"✅ Daemon started (PID {p.pid})")
    else:print("❌ Failed. Check: cat ~/.nexmesh/daemon.log")

def cmd_stop():
    pid=get_pid()
    if not pid:print("Not running");return
    try:os.kill(pid,signal.SIGTERM);time.sleep(1);PID_FILE.unlink(missing_ok=True);print(f"✅ Stopped")
    except:PID_FILE.unlink(missing_ok=True)

def cmd_status():
    pid=get_pid()
    if pid:print(f"✅ Running (PID {pid})")
    else:print("❌ Not running")

def cmd_install():
    vpy=NEXMESH_DIR/"venv"/"bin"/"python3"
    py=str(vpy) if vpy.exists() else sys.executable
    plist=f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>{PLIST_NAME}</string>
<key>ProgramArguments</key><array><string>caffeinate</string><string>-i</string><string>-s</string><string>{py}</string><string>{NEXMESH_DIR}/nexdaemon.py</string><string>run</string></array>
<key>WorkingDirectory</key><string>{NEXMESH_DIR}</string>
<key>RunAtLoad</key><true/>
<key>KeepAlive</key><dict><key>NetworkState</key><true/></dict>
<key>StandardOutPath</key><string>{LOG_FILE}</string>
<key>StandardErrorPath</key><string>{LOG_FILE}</string>
</dict></plist>"""
    PLIST_PATH.parent.mkdir(parents=True,exist_ok=True);PLIST_PATH.write_text(plist)
    subprocess.run(["launchctl","load",str(PLIST_PATH)],capture_output=True)
    print(f"✅ Auto-start installed! Bot runs on every login.")

def cmd_uninstall():
    if PLIST_PATH.exists():subprocess.run(["launchctl","unload",str(PLIST_PATH)],capture_output=True);PLIST_PATH.unlink();print("✅ Removed")
    cmd_stop()

if __name__=="__main__":
    cmds={"run":cmd_run,"start":cmd_start,"stop":cmd_stop,"status":cmd_status,"install":cmd_install,"uninstall":cmd_uninstall}
    c=sys.argv[1] if len(sys.argv)>1 else ""
    if c in cmds:cmds[c]()
    else:print("Usage: nexdaemon.py [start|stop|status|install|uninstall|run]")
