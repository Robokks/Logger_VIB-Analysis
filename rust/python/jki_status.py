"""Live JKI health display and bounded receiver log."""
import csv
import time
from datetime import datetime
from pathlib import Path

LOG = Path(__file__).resolve().parents[1]/"JKI_stream_health.csv"


def update(win):
    worker = win.worker
    pipe = getattr(worker, "pipeline", None)
    monitor = getattr(pipe, "monitor", None)
    running = bool(monitor and worker.isRunning())
    win.jki_summary.setVisible(running)
    win.jki_details.setVisible(bool(monitor))
    if not monitor:
        return
    row = monitor.snapshot()
    if not running:
        row["state"] = "STOPPED"
        row["error"] = pipe.failure or "Receiver stopped"
        row["received_hz"] = None
    row.update(analysis_skipped=pipe.skipped, processed=pipe.committed, retries=pipe.reconnects)
    state = row['state']
    hz = row["received_hz"]
    rate = f"{hz:,.0f} S/s/ch" if hz else "Measuring" if state=="LIVE" else "No stream"
    if running and not win.fault:
        target = 'CONNECTED' if state=='LIVE' and pipe.committed else 'CONNECTING' if state=='WAITING' else state
        if target!=win.state.text():
            win.set_state(target)
    win.jki_summary.setText(f"JKI  {monitor.channels} ch  {rate}   |   Gaps >{row['gap_threshold_ms']} ms: {row['arrival_gaps']}   |   DSP skips: {pipe.skipped}  ")
    win.jki_summary.setToolTip("Rolling 10 s receiver rate. No sender sample counter. See Diagnostics.")
    clock="auto / provisional" if monitor.auto_rate else "manual"
    detail = (f"{state}   •   {row['channels']} channels   •   {rate} received (10 s)   •   {row['configured_hz']:,.0f} FFT ({clock})\n"
              f"{row['messages']:,} messages   •   {row['samples_per_channel']:,} samples/channel this segment   •   Latest block: {row['last_block']:,}   •   Longest gap: {row['max_gap_ms']} ms\n"
              f"Invalid: {row['invalid']}   •   Repeated: {row['repeated']}   •   Discarded partial samples: {row['discarded_per_channel']:,}/channel   •   Flat channels: {row['flat_channels'] or 'none'}\n"
              "Source loss unknown without a sender sample counter. Arrival gaps can include network delays.")
    if row["error"]:
        detail += "\n"+row["error"]
    win.jki_details.setText(detail)
    if not running and getattr(win,'logged_stop',None) is pipe:
        return
    if not running:
        win.logged_stop=pipe
    if running and time.monotonic()<getattr(win,'next_jki_log',0):
        return
    win.next_jki_log=time.monotonic()+1
    try:
        if LOG.exists() and LOG.stat().st_size>16*1024*1024:
            LOG.replace(LOG.with_suffix('.previous.csv'))
        with LOG.open("a",newline="",encoding="utf8") as stream:
            record=dict(time=datetime.now().astimezone().isoformat(timespec="milliseconds"),host=worker.host,**row)
            writer=csv.DictWriter(stream,fieldnames=list(record))
            if stream.tell()==0:
                writer.writeheader()
            writer.writerow(record)
    except OSError as exc:
        win.jki_details.setText(detail+"\nLog unavailable: "+str(exc))
