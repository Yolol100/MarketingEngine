"""Compare two declared same-container GTM v2 exports, never execute tags."""
import hashlib
import json
import re
from .core import Blocked, bounded_json_loads, valid_field
from .export_check import _read_bound

SECTIONS={"tag":"tagId","trigger":"triggerId","variable":"variableId","folder":"folderId",
          "builtInVariable":"type","zone":"zoneId","customTemplate":"templateId",
          "client":"clientId","gtagConfig":"gtagConfigId","transformation":"transformationId"}
META={"path","workspaceId","fingerprint","tagManagerUrl"}
COLLECTIONS={"tag":"tags","trigger":"triggers","variable":"variables","folder":"folders",
             "builtInVariable":"built_in_variables","zone":"zones","customTemplate":"templates",
             "client":"clients","gtagConfig":"gtag_config","transformation":"transformations"}
VERSION_FIELDS=set(SECTIONS)|{"path","accountId","containerId","containerVersionId","name","description",
                            "deleted","container","fingerprint","tagManagerUrl"}

def _canonical(value):
    try:
        return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)
    except (ValueError,TypeError,RecursionError):
        raise Blocked("INVALID_GTM_EXPORT_VALUE") from None

def _read(path):
    suffix,raw=_read_bound(path)
    if suffix!=".json":
        raise Blocked("GTM_EXPORT_JSON_REQUIRED")
    try:
        data=bounded_json_loads(raw)
        _canonical(data)
    except (ValueError,UnicodeError,RecursionError):
        raise Blocked("INVALID_GTM_EXPORT") from None
    if not isinstance(data,dict) or type(data.get("exportFormatVersion")) is not int or data["exportFormatVersion"]!=2:
        raise Blocked("GTM_EXPORT_FORMAT_UNSUPPORTED")
    version=data.get("containerVersion")
    if not isinstance(version,dict):
        raise Blocked("INVALID_GTM_EXPORT")
    return version,hashlib.sha256(raw).hexdigest()

def _binding(v,expected):
    valid_field("gtm_container_path",expected)
    _,account,_,container=expected.split("/")
    if v.get("accountId")!=account or v.get("containerId")!=container:
        raise Blocked("GTM_CONTAINER_MISMATCH")
    nested=v.get("container")
    if not isinstance(nested,dict) or nested.get("accountId")!=account or nested.get("containerId")!=container:
        raise Blocked("GTM_CONTAINER_MISMATCH")
    if "path" in nested and nested["path"]!=expected:
        raise Blocked("GTM_CONTAINER_MISMATCH")
    public=nested.get("publicId")
    if not isinstance(public,str) or not re.fullmatch(r"GTM-[A-Z0-9]{3,32}",public):
        raise Blocked("GTM_PUBLIC_ID_UNCONFIRMED")
    if "deleted" in v and type(v["deleted"]) is not bool:
        raise Blocked("INVALID_GTM_EXPORT")
    if v.get("deleted") is True:
        raise Blocked("GTM_DELETED_VERSION")
    version_id=v.get("containerVersionId")
    if not isinstance(version_id,str) or not re.fullmatch(r"[0-9]{1,20}",version_id):
        raise Blocked("GTM_VERSION_ID_UNCONFIRMED")
    for field in ("name","description"):
        if field in v and not isinstance(v[field],str):
            raise Blocked("INVALID_GTM_VERSION_METADATA")
    if "path" in v and v["path"]!=expected+"/versions/"+version_id:
        raise Blocked("GTM_CONTAINER_MISMATCH")
    return account,container,public

def _sections(v,account,container):
    result={}
    for section,id_field in SECTIONS.items():
        if section not in v:
            result[section]=None
            continue
        items=v[section]
        if not isinstance(items,list) or len(items)>10000:
            raise Blocked("INVALID_GTM_ENTITY_LIST")
        by_id={}
        for item in items:
            if not isinstance(item,dict):
                raise Blocked("INVALID_GTM_ENTITY")
            key=item.get(id_field)
            pattern=r"(?:[A-Z][A-Z0-9_]{0,127}|[a-z][A-Za-z0-9]{0,127})" if section=="builtInVariable" else r"[0-9]{1,20}"
            if not isinstance(key,str) or not re.fullmatch(pattern,key) or key in by_id:
                raise Blocked("INVALID_OR_DUPLICATE_GTM_ENTITY_ID")
            for field,expected in (("accountId",account),("containerId",container)):
                if field in item and item[field]!=expected:
                    raise Blocked("GTM_ENTITY_TARGET_MISMATCH")
            if "workspaceId" in item and (not isinstance(item["workspaceId"],str) or
                                         not re.fullmatch(r"[0-9]{1,20}",item["workspaceId"])):
                raise Blocked("INVALID_GTM_WORKSPACE_ID")
            if "path" in item:
                pattern=(rf"accounts/{re.escape(account)}/containers/{re.escape(container)}/workspaces/([0-9]{{1,20}})/"
                         + re.escape(COLLECTIONS[section])+"/"+re.escape(key))
                match=re.fullmatch(pattern,item["path"]) if isinstance(item["path"],str) else None
                if match is None or ("workspaceId" in item and item["workspaceId"]!=match.group(1)):
                    raise Blocked("GTM_ENTITY_PATH_MISMATCH")
            by_id[key]=item
        result[section]=by_id
    return result

def _workspace(item):
    if "workspaceId" in item:
        return item["workspaceId"]
    path=item.get("path")
    return path.split("/")[5] if path else None

def _workspace_evidence(sections):
    values=[_workspace(item) for section in sections.values() if section is not None for item in section.values()]
    known={x for x in values if x is not None}
    return {"reported_distinct_ids":len(known),"entities_without_workspace":sum(x is None for x in values),
            "status":"MIXED_DECLARATIONS" if len(known)>1 else "SINGLE_DECLARATION" if known else "UNREPORTED"}

def _tag_diagnostics(sections):
    tags=sections["tag"]; triggers=sections["trigger"]
    if tags is None:
        return {"tags_reported":None,"consent_settings_reported":None,
                "nonempty_consent_settings":None,"unresolved_trigger_references":None,
                "unresolved_unique_trigger_ids":None,"trigger_reference_scope":"UNREPORTED","consent_execution":"NOT_RUN"}
    consent=0; nonempty_consent=0; unresolved=0; unresolved_unique=set()
    for tag in tags.values():
        if "consentSettings" in tag:
            if not isinstance(tag["consentSettings"],dict):
                raise Blocked("INVALID_GTM_CONSENT_SETTINGS")
            consent+=1
            nonempty_consent+=bool(tag["consentSettings"])
        for field in ("firingTriggerId","blockingTriggerId"):
            ids=tag.get(field,[])
            if not isinstance(ids,list) or len(ids)>10000 or any(not isinstance(x,str) or not re.fullmatch(r"[0-9]{1,20}",x) for x in ids):
                raise Blocked("INVALID_GTM_TRIGGER_REFERENCE")
            if triggers is not None:
                unresolved+=sum(x not in triggers for x in ids)
                unresolved_unique.update(x for x in ids if x not in triggers)
    return {"tags_reported":len(tags),"consent_settings_reported":consent,
            "nonempty_consent_settings":nonempty_consent,
            "unresolved_trigger_references":unresolved if triggers is not None else None,
            "unresolved_unique_trigger_ids":len(unresolved_unique) if triggers is not None else None,
            "trigger_reference_scope":"TRIGGER_SECTION_UNREPORTED" if triggers is None else "UNRESOLVED_MAY_BE_BUILT_IN_OR_OMITTED","consent_execution":"NOT_RUN"}

def compare(left,right,expected):
    valid_field("gtm_container_path",expected)
    a,ha=_read(left)
    aa,ac,ap=_binding(a,expected)
    b,hb=_read(right)
    ba,bc,bp=_binding(b,expected)
    if (aa,ac,ap)!=(ba,bc,bp):
        raise Blocked("GTM_PUBLIC_ID_MISMATCH")
    sa,sb=_sections(a,aa,ac),_sections(b,ba,bc)
    changes={}
    for section in SECTIONS:
        x,y=sa[section],sb[section]
        counts={"left_count":len(x) if x is not None else None,"right_count":len(y) if y is not None else None}
        if x is None or y is None:
            changes[section]={**counts,"status":"SECTION_UNREPORTED","added":None,"removed":None,"changed":None,"unchanged":None,"workspace_declaration_differences":None}
            continue
        common=x.keys()&y.keys()
        changed=sum(_canonical({k:v for k,v in x[i].items() if k not in META})!=
                    _canonical({k:v for k,v in y[i].items() if k not in META}) for i in common)
        changes[section]={**counts,"status":"DECLARED_ENTITIES_COMPARED","added":len(y.keys()-x.keys()),
                          "removed":len(x.keys()-y.keys()),"changed":changed,"unchanged":len(common)-changed,
                          "workspace_declaration_differences":sum(_workspace(x[i])!=_workspace(y[i]) for i in common)}
    container_changed=_canonical({k:v for k,v in a["container"].items() if k not in META})!=_canonical({k:v for k,v in b["container"].items() if k not in META})
    return {"status":"LOCAL_GTM_EXPORT_COMPARISON","left_sha256":ha,"right_sha256":hb,
            "same_declared_container":True,"same_export_bytes":ha==hb,"container_record_changed":container_changed,
            "sections":changes,"left_diagnostics":_tag_diagnostics(sa),"right_diagnostics":_tag_diagnostics(sb),
            "comparison_scope":"KNOWN_SECTIONS_TOP_LEVEL_METADATA_EXCLUDED_LIST_ORDER_PRESERVED",
            "unrecognized_version_field_counts":{"left":len(set(a)-VERSION_FIELDS),"right":len(set(b)-VERSION_FIELDS)},
            "target_binding":"DECLARED_EXPORT_IDENTITY_ONLY",
            "version_metadata_changed":{k:(k in a,k in a and a[k])!=(k in b,k in b and b[k]) for k in ("containerVersionId","name","description","deleted")},
            "workspace_declarations":{"left":_workspace_evidence(sa),"right":_workspace_evidence(sb)},
            "provider_identity":"UNVERIFIED","current_live_version":"NOT_RUN","workspace_identity":"UNVERIFIED",
            "configuration_completeness":"UNVERIFIED","import_compatibility":"NOT_RUN",
            "live_read_allowed":False,"live_write_allowed":False}
