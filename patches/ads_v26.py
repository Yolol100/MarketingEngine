"""Narrow compatibility overlay for pinned MCP Ads source; no credential/write changes."""
import ast, hashlib, pathlib, sys
PINS={"google_ads.py":"e7717bf06f5bbd33de2b838141f72fb130dca462aeacfc38421dcf056921c81d",
      "google_ads_advanced.py":"99656bb5a5156bfb37ada51ed0233c95204b1bb3394c37c4597d9e77bb57415f"}
def update(text,name,changes):
    n=next(n for n in ast.parse(text).body if isinstance(n,ast.FunctionDef) and n.name==name)
    lines=text.splitlines(keepends=True)
    original="".join(lines[n.lineno-1:n.end_lineno]); new=original
    for old,replacement in changes:
        if new.count(old)!=1:raise RuntimeError("patch anchor changed: "+name+" "+old)
        new=new.replace(old,replacement)
    return "".join(lines[:n.lineno-1])+new+"".join(lines[n.end_lineno:])
def patch(root):
    files={}
    for file,sha in PINS.items():
        p=root/"tools"/file
        raw=p.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=sha:raise RuntimeError("upstream pin changed: "+file)
        files[file]=raw.decode("utf-8")
    s=files["google_ads.py"]
    s=update(s,"google_ads_change_history",[
        ("change_event.change_resource_operation","change_event.resource_change_operation"),
        ("ce.change_resource_operation.name","ce.resource_change_operation.name")])
    s=update(s,"google_ads_video_performance",[
        ("metrics.video_views, metrics.video_view_rate","metrics.video_trueview_views, metrics.video_trueview_view_rate"),
        ("metrics.average_cpv,","metrics.trueview_average_cpv,"),
        ("int(m.video_views)","int(m.video_trueview_views)"),
        ("_pct(m.video_view_rate)","_pct(m.video_trueview_view_rate)"),
        ("float(m.average_cpv)","float(m.trueview_average_cpv)")])
    files["google_ads.py"]=s
    s=files["google_ads_advanced.py"]
    s=update(s,"google_ads_experiments",[
        ('    where_clause = ""','    if status_filter not in ("active", "ended", "all"):\n        return {"error": "invalid status_filter; use active, ended or all"}\n    where_clause = ""'),
        ("('INITIATED', 'PROMOTED', 'RUNNING')","('SETUP', 'INITIATED', 'ENABLED', 'PROMOTED')"),
        ("experiment.status = 'ENDED'","experiment.status IN ('HALTED', 'GRADUATED', 'REMOVED')"),
        ("SELECT experiment.id, experiment.name, experiment.description,","SELECT experiment.experiment_id, experiment.name, experiment.description,"),
        ("experiment.end_date, experiment.traffic_split_percent","experiment.end_date"),
        ('        experiments.append({','''        experiment_id = int(exp.experiment_id)
        arms = _search(f"""
            SELECT experiment_arm.name, experiment_arm.control, experiment_arm.traffic_split
            FROM experiment_arm
            WHERE experiment.experiment_id = {experiment_id}
            LIMIT 100
        """, customer_id)
        splits = [{"name": a.experiment_arm.name, "control": bool(a.experiment_arm.control),
                   "traffic_split_pct": int(a.experiment_arm.traffic_split)} for a in arms]
        treatments = [a["traffic_split_pct"] for a in splits if not a["control"]]
        treatment_split = treatments[0] if len(splits) == 2 and len(treatments) == 1 and sum(a["traffic_split_pct"] for a in splits) == 100 else None
        experiments.append({'''),
        ('"id": str(exp.id),','"id": str(experiment_id),'),
        ('"traffic_split_pct": exp.traffic_split_percent,','"traffic_split_pct": treatment_split,\n            "arms": splits,')])
    files["google_ads_advanced.py"]=s
    for file,text in files.items():
        ast.parse(text)
        (root/"tools"/file).write_text(text,encoding="utf-8")
if __name__=="__main__":patch(pathlib.Path(sys.argv[1]))
