import os, time
SUBSYS = [("modem", "/sys/bus/msm_subsys/devices/subsys0/state", "/dev/subsys_modem")]
fds = {}
def log(msg):
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)
while True:
    for name, spath, dpath in SUBSYS:
        try:
            st = open(spath).read().strip()
        except OSError:
            continue
        if st != "ONLINE":
            if name in fds:
                try:
                    os.close(fds.pop(name))
                except OSError:
                    pass
            try:
                fds[name] = os.open(dpath, os.O_RDWR)
                log(f"re-held {name} (was {st})")
            except OSError as e:
                log(f"open fail {name}: {e}")
        elif name not in fds:
            try:
                fds[name] = os.open(dpath, os.O_RDWR)
                log(f"held {name}")
            except OSError as e:
                log(f"open fail {name}: {e}")
    time.sleep(5)
