#!/usr/bin/env python3
"""JSON-lines interface for review, explicit simulation and hardware-gated tuning."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from hardware import LIVE_READY, LIVE_BLOCKER, READINESS, LiveRadio
from timing import FIXED_HOLD_TARGET_SECONDS, FIXED_HOLD_COMMAND_SECONDS
from policy import Policy
from reports import save_report
from session import run_points
from simulator import VirtualClock, SimulatedRadio
from tuner import schedule
from radio_io import RadioError, SerialPort
from probe import run as run_probe, save_probe_result


def emit(event): print(json.dumps(event,allow_nan=False),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("plan","capabilities","simulate","run","diagnostic","verify-point"))
    parser.add_argument("--band",action="append",choices=sorted({p.band for p in schedule()}))
    parser.add_argument("--limit",type=int)
    parser.add_argument("--port")
    parser.add_argument("--point-index",type=int,help="One-based reviewed point for one-point verification")
    parser.add_argument("--allow-transmit",action="store_true",help="Explicit operator consent for a diagnostic or one-point verification")
    parser.add_argument("--report-dir",type=Path,default=Path(__file__).parent/"results")
    parser.add_argument("--scenario",choices=("matched","timeout","zero-power","wrong-frequency","disconnect"),default="matched")
    args=parser.parse_args()
    try:
        if args.point_index is not None and args.action!="verify-point":
            raise RadioError("--point-index is only valid for one-point verification")
        if args.action=="diagnostic":
            if not args.allow_transmit: raise RadioError("The fixed-hold diagnostic requires explicit transmit permission")
            if not args.port: raise RadioError("A USB serial port is required")
            if args.band or args.limit: raise RadioError("The diagnostic uses the current frequency only")
            result={"verified_carrier":False,"outcome":"running"}
            try:
                with SerialPort(args.port,19200) as connection:
                    run_probe(connection,result,FIXED_HOLD_COMMAND_SECONDS,emit=emit,countdown_seconds=5)
                result["outcome"]="completed"
            except KeyboardInterrupt:
                result["outcome"]="cancelled";result["failure"]="Cancelled by operator"
            except Exception as exc:
                result["outcome"]="error";result["failure"]=str(exc)
            path=save_probe_result(result,args.report_dir)
            emit({"event":"diagnostic_result","outcome":result["outcome"],"restored":result.get("restored",False),"failure":result.get("failure"),"report":path,"verified_carrier":False})
            return 0 if result["outcome"]=="completed" and result.get("restored") else 1
        points=[p for p in schedule() if not args.band or p.band in args.band]
        if args.limit is not None:
            if not 1<=args.limit<=len(points): raise RadioError("Invalid selected point limit")
            points=points[:args.limit]
        if args.action=="capabilities":
            emit({"event":"capabilities","version":Path(__file__).with_name("VERSION").read_text().strip(),"live_ready":LIVE_READY,"readiness":READINESS,"fixed_hold_target_seconds":FIXED_HOLD_TARGET_SECONDS,"fixed_hold_command_seconds":FIXED_HOLD_COMMAND_SECONDS,"stable_seconds":Policy().stable_seconds,"maximum_seconds":Policy().maximum_seconds,"blocker":LIVE_BLOCKER});return 0
        if args.action=="plan":
            emit({"event":"plan","points":[asdict(p) for p in points]});return 0
        if args.action=="verify-point":
            if not args.allow_transmit: raise RadioError("One-point verification requires explicit transmit permission")
            if not args.port: raise RadioError("A USB serial port is required")
            if args.band or args.limit or args.point_index is None or not 1<=args.point_index<=len(schedule()):
                raise RadioError("Select exactly one reviewed point with --point-index")
            point=schedule()[args.point_index-1]
            report=run_points(LiveRadio(args.port,verification_only=True),[point],emit=emit)
        elif args.action=="run":
            if not LIVE_READY: raise RadioError(LIVE_BLOCKER)
            if not args.allow_transmit: raise RadioError("Live tuning requires explicit transmit permission")
            if not args.port: raise RadioError("A USB serial port is required")
            report=run_points(LiveRadio(args.port),points,emit=emit)
        else:
            clock=VirtualClock()
            report=run_points(SimulatedRadio(clock,args.scenario),points,clock=clock,wait=clock.sleep,emit=emit)
        paths=save_report(report,args.report_dir)
        verification_passed=(report.outcome=="completed" and not report.simulated and report.restored and not report.errors
            and len(report.points)==1 and report.points[0].outcome=="matched")
        emit({"event":"result","verification_passed":verification_passed if args.action=="verify-point" else None,"simulated":report.simulated,"outcome":report.outcome,"restored":report.restored,"selected":report.selected_points,"recorded":len(report.points),"errors":report.errors,"reports":paths})
        if args.action=="verify-point": return 0 if verification_passed else 1
        return 0 if report.outcome=="completed" and report.restored else 1
    except (RadioError,OSError,ValueError) as exc:
        emit({"event":"error","message":str(exc)});return 2


if __name__=="__main__": raise SystemExit(main())
