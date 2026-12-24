#!/usr/bin/env python3
"""
vputop - Monitor interactivo estilo htop para la VPU Linlon-V5 (mvx) en Orange Pi RV2 (SpacemiT K1 / Ky X1).
Uso:
  sudo vputop            # Modo interactivo TUI (q para salir, +/- velocidad)
  sudo vputop --once     # Imprime un resumen instantáneo (1s de muestreo) y sale
"""

import argparse
import curses
import glob
import os
import re
import struct
import sys
import time

DEV_DIR = "/sys/bus/platform/drivers/amvx_dev/c0500000.linlon-v5"
DBG_DEV = "/sys/kernel/debug/amvx_dev0"
DBG_SESS = "/sys/kernel/debug/amvx_if0/session"
CLK_RATE = "/sys/kernel/debug/clk/vpu_clk/clk_rate"


def read_text(path: str, default: str = "") -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except OSError:
        return default


def decode_fourcc(hex_str: str) -> str:
    try:
        val = int(hex_str, 16)
        if val == 0:
            return "-"
        raw = struct.pack("<I", val)
        s = "".join(chr(b) if 32 <= b <= 126 else "" for b in raw).strip()
        return s or hex_str
    except Exception:
        return hex_str


def get_vpu_clk_mhz() -> float:
    txt = read_text(CLK_RATE).strip()
    if txt.isdigit():
        return int(txt) / 1e6
    summary = read_text("/sys/kernel/debug/clk/clk_summary")
    for line in summary.splitlines():
        if "vpu_clk" in line and "linlon" in line:
            parts = line.split()
            for p in parts:
                if p.isdigit() and int(p) > 1_000_000:
                    return int(p) / 1e6
    dvfs = read_text(f"{DEV_DIR}/dvfs_max_freq").strip()
    if dvfs.isdigit():
        return int(dvfs) / 1e6
    return 0.0


def get_regs_and_sched() -> dict:
    info = {
        "hw_id": "-",
        "ncores": 2,
        "nlsid": 4,
        "enable": 0,
        "lsid_used": 0,
        "pending": 0,
    }
    regs = read_text(f"{DBG_DEV}/regs")
    for line in regs.splitlines():
        if "=" in line:
            k, v = [x.strip() for x in line.split("=", 1)]
            try:
                iv = int(v, 16) if v.startswith("0x") else int(v)
            except ValueError:
                iv = 0
            if k == "HARDWARE_ID":
                info["hw_id"] = v
            elif k == "NCORES":
                info["ncores"] = iv
            elif k == "NLSID":
                info["nlsid"] = iv
            elif k == "ENABLE":
                info["enable"] = iv

    sched = read_text(f"{DBG_DEV}/sched")
    in_pending = False
    lsid_used = 0
    pending = 0
    for line in sched.splitlines():
        s = line.strip()
        if s.startswith("pending:"):
            in_pending = True
            continue
        if not in_pending and s.startswith("MVX session"):
            val = s.split(":", 1)[1].strip()
            if val and set(val) != {"0"}:
                lsid_used += 1
        elif in_pending and s:
            pending += 1
    info["lsid_used"] = lsid_used
    info["pending"] = pending
    return info


def get_irq_count() -> int:
    txt = read_text("/proc/interrupts")
    for line in txt.splitlines():
        if "linlon" in line or "mvx" in line:
            parts = line.split()
            total = 0
            for p in parts[1:]:
                if p.isdigit():
                    total += int(p)
                else:
                    break
            return total
    return 0


def get_power_times() -> tuple[str, int, int]:
    status = read_text(f"{DEV_DIR}/power/runtime_status", "unknown").strip()
    act = read_text(f"{DEV_DIR}/power/runtime_active_time", "0").strip()
    susp = read_text(f"{DEV_DIR}/power/runtime_suspended_time", "0").strip()
    return (
        status,
        int(act) if act.isdigit() else 0,
        int(susp) if susp.isdigit() else 0,
    )


def get_cma_and_mem() -> dict:
    mem = {}
    for line in read_text("/proc/meminfo").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            num = v.strip().split()[0]
            if num.isdigit():
                mem[k.strip()] = int(num)  # kB
    return {
        "cma_total_kb": mem.get("CmaTotal", 0),
        "cma_free_kb": mem.get("CmaFree", 0),
        "mem_total_kb": mem.get("MemTotal", 0),
        "mem_avail_kb": mem.get("MemAvailable", 0),
    }


def get_temps_c() -> list[float]:
    temps = []
    for p in sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp")):
        t = read_text(p).strip()
        if t.lstrip("-").isdigit():
            temps.append(int(t) / 1000.0)
    return temps


def parse_port_stat(txt: str) -> dict:
    res = {
        "w": 0,
        "h": 0,
        "fourcc": "-",
        "bufs": 0,
        "queued": 0,
        "streaming": 0,
        "error": 0,
    }
    for line in txt.splitlines():
        if ":" not in line:
            continue
        k, v = [x.strip() for x in line.split(":", 1)]
        if k == "width" and v.isdigit():
            res["w"] = int(v)
        elif k == "height" and v.isdigit():
            res["h"] = int(v)
        elif k == "pixelformat":
            res["fourcc"] = decode_fourcc(v)
        elif k == "num_buffers" and v.isdigit():
            res["bufs"] = int(v)
        elif k == "queued_count" and v.isdigit():
            res["queued"] = int(v)
        elif k == "streaming" and v.isdigit():
            res["streaming"] = int(v)
        elif k == "error" and v.isdigit():
            res["error"] = int(v)
    return res


def get_sessions() -> dict[str, dict]:
    sessions = {}
    for path in sorted(glob.glob(f"{DBG_SESS}/*")):
        if not os.path.isdir(path):
            continue
        sid = os.path.basename(path)
        p0 = parse_port_stat(read_text(f"{path}/port0/stat"))
        p1 = parse_port_stat(read_text(f"{path}/port1/stat"))
        fw = read_text(f"{path}/fw/stat")
        m = re.search(r"Msg host->mve\s*:\s*wr=\s*(\d+),\s*rd=\s*(\d+),\s*avail=\s*(\d+)", fw)
        wr, rd, avail = (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (0, 0, 0)
        sessions[sid] = {
            "id": sid[-8:],
            "in_fmt": p0["fourcc"],
            "out_fmt": p1["fourcc"],
            "in_res": f"{p0['w']}x{p0['h']}",
            "out_res": f"{p1['w']}x{p1['h']}",
            "in_buf": f"{p0['queued']}/{p0['bufs']}",
            "out_buf": f"{p1['queued']}/{p1['bufs']}",
            "streaming": p0["streaming"] or p1["streaming"],
            "err": p0["error"] + p1["error"],
            "msg_rd": rd,
            "msg_avail": avail,
        }
    return sessions


def get_vpu_processes() -> dict[int, dict]:
    hz = os.sysconf(os.sysconf_names["SC_CLK_TCK"])
    procs = {}
    for fd_dir in glob.glob("/proc/[0-9]*/fd"):
        pid_str = fd_dir.split("/")[2]
        if not pid_str.isdigit():
            continue
        pid = int(pid_str)
        uses_vpu = False
        uses_tcm = False
        try:
            for entry in os.listdir(fd_dir):
                target = os.readlink(f"{fd_dir}/{entry}")
                if "/dev/video0" in target:
                    uses_vpu = True
                elif "/dev/tcm" in target:
                    uses_tcm = True
        except OSError:
            continue
        if uses_tcm and "/dev/tcm" not in read_text(f"/proc/{pid}/maps"):
            uses_tcm = False
        if not (uses_vpu or uses_tcm):
            continue
        stat_txt = read_text(f"/proc/{pid}/stat")
        if not stat_txt:
            continue
        rparen = stat_txt.rfind(")")
        if rparen < 0:
            continue
        comm = stat_txt[stat_txt.find("(") + 1 : rparen]
        fields = stat_txt[rparen + 2 :].split()
        if len(fields) < 22:
            continue
        cpu_sec = (int(fields[11]) + int(fields[12])) / hz
        rss_mb = int(fields[21]) * (os.sysconf("SC_PAGE_SIZE") / (1024 * 1024))
        cmd_raw = read_text(f"/proc/{pid}/cmdline").replace("\x00", " ").strip()
        cmd_raw = re.sub(r"(rtsp://)[^/\s@]+@", r"\1***@", cmd_raw)
        # Extract concise label (e.g. rtsp stream name or detector)
        label = comm
        m_rtsp = re.search(r"rtsp://[^/\s]+/([^\s]+)", cmd_raw)
        if m_rtsp:
            label = f"{comm} [{m_rtsp.group(1)}]"
        elif "frigate.detector" in cmd_raw:
            label = cmd_raw
        elif cmd_raw:
            label = cmd_raw[:48]
        dev_tag = "VPU+TCM" if (uses_vpu and uses_tcm) else ("VPU" if uses_vpu else "TCM(2TOPS)")
        procs[pid] = {
            "pid": pid,
            "dev": dev_tag,
            "cpu_sec": cpu_sec,
            "rss_mb": rss_mb,
            "label": label,
        }
    return procs


def make_bar(pct: float, width: int = 24) -> str:
    pct = max(0.0, min(100.0, pct))
    filled = int(round((pct / 100.0) * width))
    return "[" + ("|" * filled) + ("." * (width - filled)) + f" {pct:5.1f}%]"


class Snapshotter:
    def __init__(self):
        self.prev_t = time.monotonic()
        self.prev_irq = get_irq_count()
        _, self.prev_act, self.prev_susp = get_power_times()
        self.prev_sess = get_sessions()
        self.prev_procs = get_vpu_processes()

    def sample(self) -> dict:
        now = time.monotonic()
        dt = max(0.05, now - self.prev_t)

        irq = get_irq_count()
        irq_rate = max(0.0, (irq - self.prev_irq) / dt)

        pwr_status, act, susp = get_power_times()
        d_act = max(0, act - self.prev_act)
        d_susp = max(0, susp - self.prev_susp)
        if d_act + d_susp > 0:
            active_pct = (d_act / (d_act + d_susp)) * 100.0
        else:
            active_pct = 100.0 if pwr_status == "active" else 0.0

        sess = get_sessions()
        sess_rows = []
        total_msg_rate = 0.0
        for sid, s in sess.items():
            prev_rd = self.prev_sess.get(sid, {}).get("msg_rd", s["msg_rd"])
            rate = max(0.0, (s["msg_rd"] - prev_rd) / dt)
            total_msg_rate += rate
            row = dict(s)
            row["msg_s"] = rate
            sess_rows.append(row)
        sess_rows.sort(key=lambda r: r["msg_s"], reverse=True)

        procs = get_vpu_processes()
        proc_rows = []
        for pid, p in procs.items():
            prev_cpu = self.prev_procs.get(pid, {}).get("cpu_sec", p["cpu_sec"])
            cpu_pct = max(0.0, ((p["cpu_sec"] - prev_cpu) / dt) * 100.0)
            row = dict(p)
            row["cpu_pct"] = cpu_pct
            proc_rows.append(row)
        proc_rows.sort(key=lambda r: (r["dev"] != "VPU", -r["cpu_pct"]))

        self.prev_t = now
        self.prev_irq = irq
        self.prev_act, self.prev_susp = act, susp
        self.prev_sess = sess
        self.prev_procs = procs

        return {
            "clk_mhz": get_vpu_clk_mhz(),
            "regs": get_regs_and_sched(),
            "pwr_status": pwr_status,
            "active_pct": active_pct,
            "irq_rate": irq_rate,
            "total_msg_rate": total_msg_rate,
            "mem": get_cma_and_mem(),
            "temps": get_temps_c(),
            "sessions": sess_rows,
            "procs": proc_rows,
        }


def format_plain(data: dict) -> str:
    r = data["regs"]
    m = data["mem"]
    cma_tot = m["cma_total_kb"] / 1024.0
    cma_used = max(0.0, (m["cma_total_kb"] - m["cma_free_kb"]) / 1024.0)
    cma_pct = (cma_used / cma_tot * 100.0) if cma_tot > 0 else 0.0
    ram_tot = m["mem_total_kb"] / 1024.0
    ram_used = max(0.0, (m["mem_total_kb"] - m["mem_avail_kb"]) / 1024.0)
    ram_pct = (ram_used / ram_tot * 100.0) if ram_tot > 0 else 0.0
    t_str = " / ".join(f"{t:.1f}°C" for t in data["temps"]) or "-"

    # Estimate dynamic VPU activity bar (~3600 IRQ/s ≈ multi-1080p / 4K60 ceiling on Linlon-V5)
    load_est = min(100.0, (data["irq_rate"] / 3600.0) * 100.0)
    slot_pct = (r["lsid_used"] / max(1, r["nlsid"])) * 100.0

    lines = [
        f"Orange Pi RV2 - VPU Monitor (Linlon-V5 / mvx {r['hw_id']}) | Temp: {t_str}",
        f"  Estado VPU : {data['pwr_status'].upper():8s} | Reloj: {data['clk_mhz']:.1f} MHz | Nucleos VPU: {r['ncores']} | Slots HW (LSID): {r['lsid_used']}/{r['nlsid']} (cola: {r['pending']})",
        f"  Actividad  : {make_bar(load_est)}  {data['irq_rate']:6.1f} IRQs/s | RPC Firmware: {data['total_msg_rate']:6.1f} msgs/s",
        f"  Slots LSID : {make_bar(slot_pct)}  Multiplexado HW activo ({data['active_pct']:5.1f}% awake)",
        f"  CMA Pool   : {make_bar(cma_pct)}  {cma_used:5.1f}/{cma_tot:5.0f} MiB ({m['cma_free_kb']/1024.0:.1f} MiB libres + cache reclamable)",
        f"  RAM Host   : {make_bar(ram_pct)}  {ram_used:6.0f} / {ram_tot:5.0f} MiB",
        "",
        f"SESIONES HARDWARE VPU ACTIVAS ({len(data['sessions'])}):",
        f"  {'SESSION':<10} {'CODEC':<12} {'RES IN -> OUT':<21} {'BUFS IN':<8} {'BUFS OUT':<9} {'MSGS/s':>8} {'STATE':<8} {'ERR':>3}",
    ]
    if not data["sessions"]:
        lines.append("  (sin streams abiertos en la VPU)")
    for s in data["sessions"]:
        st = "STREAM" if s["streaming"] else "IDLE"
        lines.append(
            f"  {s['id']:<10} {s['in_fmt']+'->'+s['out_fmt']:<12} {s['in_res']+' -> '+s['out_res']:<21} "
            f"{s['in_buf']:<8} {s['out_buf']:<9} {s['msg_s']:8.1f} {st:<8} {s['err']:3d}"
        )

    lines.append("")
    lines.append(f"PROCESOS USANDO HARDWARE VPU / TCM ({len(data['procs'])}):")
    lines.append(f"  {'PID':>7}  {'BLOQUE':<11} {'%CPU':>6} {'RAM(MB)':>8}  {'PROCESO / STREAM'}")
    if not data["procs"]:
        lines.append("  (ninguno)")
    for p in data["procs"]:
        lines.append(
            f"  {p['pid']:7d}  {p['dev']:<11} {p['cpu_pct']:6.1f} {p['rss_mb']:8.1f}  {p['label']}"
        )
    return "\n".join(lines)


def run_tui(interval: float) -> None:
    snap = Snapshotter()
    time.sleep(0.35)

    def _loop(stdscr):
        nonlocal interval
        curses.curs_set(0)
        stdscr.nodelay(True)
        if curses.has_colors():
            curses.start_color()
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_CYAN, -1)
            curses.init_pair(2, curses.COLOR_GREEN, -1)
            curses.init_pair(3, curses.COLOR_YELLOW, -1)
            curses.init_pair(4, curses.COLOR_BLACK, curses.COLOR_CYAN)
            curses.init_pair(5, curses.COLOR_RED, -1)

        next_t = 0.0
        data = None
        while True:
            now = time.monotonic()
            if data is None or now >= next_t:
                data = snap.sample()
                next_t = now + interval

                stdscr.erase()
                max_y, max_x = stdscr.getmaxyx()
                lines = format_plain(data).splitlines()
                for idx, line in enumerate(lines):
                    if idx >= max_y - 1:
                        break
                    attr = curses.A_NORMAL
                    if curses.has_colors():
                        if idx == 0:
                            attr = curses.color_pair(4) | curses.A_BOLD
                            line = line.ljust(max_x - 1)
                        elif line.startswith("SESIONES") or line.startswith("PROCESOS"):
                            attr = curses.color_pair(1) | curses.A_BOLD
                        elif "SESSION" in line or "BLOQUE" in line:
                            attr = curses.color_pair(3) | curses.A_BOLD
                        elif "Actividad" in line or "CMA Pool" in line:
                            attr = curses.color_pair(2)
                    try:
                        stdscr.addnstr(idx, 0, line, max_x - 1, attr)
                    except curses.error:
                        pass

                footer = f" q: salir | +/-: refresco ({interval:.1f}s) | /sys/kernel/debug/amvx_* "
                if max_y > 2:
                    try:
                        stdscr.addnstr(
                            max_y - 1,
                            0,
                            footer.ljust(max_x - 1),
                            max_x - 1,
                            curses.color_pair(4) if curses.has_colors() else curses.A_REVERSE,
                        )
                    except curses.error:
                        pass
                stdscr.refresh()

            ch = stdscr.getch()
            if ch in (ord("q"), ord("Q"), 27):
                break
            elif ch in (ord("+"), ord("=")):
                interval = max(0.3, round(interval - 0.2, 1))
                next_t = 0.0
            elif ch == ord("-"):
                interval = min(5.0, round(interval + 0.2, 1))
                next_t = 0.0
            time.sleep(0.05)

    curses.wrapper(_loop)


def main() -> None:
    parser = argparse.ArgumentParser(description="Monitor tipo htop para la VPU Linlon-V5 de Orange Pi RV2")
    parser.add_argument("--once", action="store_true", help="Muestra una captura de 1s en texto plano y sale")
    parser.add_argument("-d", "--delay", type=float, default=1.0, help="Intervalo de refresco en segundos (default: 1.0)")
    args = parser.parse_args()

    if os.geteuid() != 0:
        os.execvp("sudo", ["sudo", sys.executable, os.path.abspath(__file__), *sys.argv[1:]])

    if args.once or not sys.stdout.isatty():
        snap = Snapshotter()
        time.sleep(max(0.5, min(2.0, args.delay)))
        print(format_plain(snap.sample()))
    else:
        try:
            run_tui(max(0.3, args.delay))
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
