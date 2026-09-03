from __future__ import annotations

import argparse,json
from collections import Counter
from pathlib import Path

SUPPORTED={"person","phone","vehicle","organization","location","account","transaction","device","imei","imsi","email","social_handle","ip_address","case","event","date_time","SAME_ENTITY","DIFFERENT_ENTITY","UNCERTAIN","NO_RELATION","called","messaged","contacted","uses","owns","registered_to","transferred_money_to","received_money_from","travelled_with","seen_at","located_at","member_of","employed_by","associated_with","related_to","participant_in"}


def validate(paths:list[Path])->list[str]:
    errors=[];seen=set();split_groups={}
    for path in paths:
        for line_no,line in enumerate(path.read_text(encoding="utf-8").splitlines(),1):
            try:row=json.loads(line)
            except json.JSONDecodeError as exc:errors.append(f"{path}:{line_no}: invalid JSON: {exc}");continue
            provenance=row.get("provenance")
            if not provenance:errors.append(f"{path}:{line_no}: missing provenance")
            signature=json.dumps(row,sort_keys=True)
            if signature in seen:errors.append(f"{path}:{line_no}: duplicate example")
            seen.add(signature)
            if row.get("reviewed") is not True:errors.append(f"{path}:{line_no}: unreviewed label cannot be gold")
            label=row.get("label") or row.get("predicate")
            if label and label not in SUPPORTED:errors.append(f"{path}:{line_no}: unsupported label {label}")
            for span in row.get("spans",[]):
                if span.get("start",-1)<0 or span.get("end",0)<=span.get("start",-1) or span.get("end",0)>len(row.get("text","")):errors.append(f"{path}:{line_no}: invalid span offsets")
            split=row.get("split");groups=(provenance or {}).get("case_groups",[(provenance or {}).get("case_group")])
            for group in (x for x in groups if x is not None):
                if split and group in split_groups and split_groups[group]!=split:errors.append(f"{path}:{line_no}: case {group} overlaps {split_groups[group]}/{split}")
                elif split:split_groups[group]=split
    labels=Counter()
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:row=json.loads(line);labels[row.get("label") or row.get("predicate") or "unlabeled"]+=1
            except json.JSONDecodeError:pass
    if labels and min(labels.values())/sum(labels.values())<.01:errors.append(f"class imbalance warning: {dict(labels)}")
    return errors


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("files",type=Path,nargs="+");args=parser.parse_args();issues=validate(args.files);print("\n".join(issues) if issues else "Dataset validation passed.");raise SystemExit(bool(issues))
