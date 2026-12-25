"""Serialize recorded results; simulation is explicit in every report format."""
import csv
import datetime as dt
import json
from pathlib import Path


def swr_text(raw):
    if raw is None: return "unmeasured"
    if not isinstance(raw,int) or not 0<=raw<=255: return "invalid"
    for lo,hi,a,b in ((0,48,1,1.5),(48,80,1.5,2),(80,120,2,3)):
        if lo<=raw<=hi: return f"{a+(b-a)*(raw-lo)/(hi-lo):.2f}"
    return ">3.00"


def save_report(report,directory):
    directory=Path(directory)
    label="simulation" if report.simulated else "radio"
    folder=directory/(label+"-"+dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    folder.mkdir(parents=True,exist_ok=False)
    data=report.to_dict()
    (folder/"results.json").write_text(json.dumps(data,indent=2,allow_nan=False)+"\n")
    with (folder/"results.csv").open("w",newline="") as stream:
        writer=csv.writer(stream)
        writer.writerow(("simulated","band","frequency_hz","requested_watts","outcome","duration_seconds","last_swr_raw","last_swr_approx","last_forward_raw","observed_watts","error"))
        for point in report.points:
            last=point.samples[-1] if point.samples else {}
            writer.writerow((report.simulated,point.band,point.frequency_hz,point.requested_watts,point.outcome,round(point.duration_seconds,3),last.get("swr_raw"),swr_text(last.get("swr_raw")),last.get("forward_raw"),last.get("observed_watts"),point.error))
    lines=["# "+("SIMULATED — no radio accessed" if report.simulated else "IC-7300 recorded radio results"),"",f"Outcome: {report.outcome}. Settings restored: {report.restored}.","", "| Band | Frequency, MHz | Requested W | Outcome | Seconds | Last SWR, approx | Forward raw |", "|---|---:|---:|---|---:|---:|---:|"]
    for point in report.points:
        last=point.samples[-1] if point.samples else {}
        lines.append(f"| {point.band} | {point.frequency_hz/1e6:.6f} | {point.requested_watts} | {point.outcome} | {point.duration_seconds:.2f} | {swr_text(last.get('swr_raw'))} | {last.get('forward_raw','unmeasured')} |")
    lines.extend(["","Raw meter values are retained in JSON. Observed watts are left unmeasured when calibration is unavailable. Requested power is never substituted for a measurement."])
    if report.errors: lines.extend(["","Errors:",*('- '+str(error) for error in report.errors)])
    (folder/"results.md").write_text("\n".join(lines)+"\n")
    return {name:str(folder/("results."+name)) for name in ("json","csv","md")}
