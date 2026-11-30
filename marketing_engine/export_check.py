"""Offline structure check of one explicitly authorized export; not import approval."""
import csv
import io
import math
import os
import re
import stat
import zipfile
import zlib
from .core import Blocked, private_path, bounded_json_loads
from .local_exports import SENSITIVE, _unsafe, _identity, _same_open_file, _bound_path, _directory_stamp, _require_directory

MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 100000
MAX_COLUMNS = 256
MAX_MEMBERS = 1000
MAX_EXPANDED = 128 * 1024 * 1024

def _read_bound(filename, *, allowed_suffixes=(".csv",".json",".zip")):
    path=private_path(filename)
    if path.suffix.lower() not in allowed_suffixes or SENSITIVE.search(path.name):
        raise Blocked("UNSUPPORTED_OR_SENSITIVE_EXPORT")
    expected=path.lstat()
    if _unsafe(expected) or expected.st_size > MAX_BYTES:
        raise Blocked("UNSAFE_OR_OVERSIZE_EXPORT")
    parent=_directory_stamp(path.parent)
    flags=os.O_RDONLY | getattr(os,"O_BINARY",0) | getattr(os,"O_NOFOLLOW",0)
    with os.fdopen(os.open(path,flags),"rb") as stream:
        first=os.fstat(stream.fileno())
        if _unsafe(first) or not _same_open_file(expected,first):
            raise Blocked("EXPORT_CHANGED")
        _bound_path(stream,path)
        _require_directory(path.parent,parent)
        raw=stream.read(MAX_BYTES+1)
        last=os.fstat(stream.fileno())
        _bound_path(stream,path)
        if len(raw)!=expected.st_size or len(raw)>MAX_BYTES or _unsafe(last) or _identity(last)!=_identity(first):
            raise Blocked("EXPORT_CHANGED")
        if private_path(path)!=path or _identity(path.lstat())!=_identity(expected):
            raise Blocked("EXPORT_CHANGED")
        _require_directory(path.parent,parent)
    return path.suffix.lower(),raw

def _read_json(filename, *, required_code, invalid_code, max_bytes=MAX_BYTES, parse_float=float):
    """Reuse the bound file read; retain caller-specific format and parse errors."""
    suffix, raw = _read_bound(filename)
    if suffix != ".json" or len(raw) > max_bytes:
        raise Blocked(required_code)
    try:
        return bounded_json_loads(raw, parse_float=parse_float), raw
    except (ValueError, UnicodeError, RecursionError):
        raise Blocked(invalid_code) from None

def _text(raw):
    if raw.startswith((b"\xff\xfe",b"\xfe\xff")):
        return raw.decode("utf-16",errors="strict")
    return raw.decode("utf-8-sig",errors="strict")

def _csv(raw,delimiter):
    text=_text(raw)
    if "\x00" in text:
        raise Blocked("INVALID_CSV")
    reader=csv.reader(io.StringIO(text,newline=""),delimiter=delimiter,strict=True)
    rows=0
    widths=set()
    formulas=0
    for row in reader:
        rows+=1
        if rows>MAX_ROWS or len(row)>MAX_COLUMNS:
            raise Blocked("EXPORT_STRUCTURE_LIMIT")
        widths.add(len(row))
        for cell in row:
            stripped=cell.lstrip()
            if stripped.startswith(("=","+","-","@")) or cell.startswith(("\t","\r","\n")):
                formulas+=1
    return {"structure":"CSV_PARSED" if rows else "EMPTY",
            "rows_including_headers":rows,"row_widths":sorted(widths),
            "uniform_width":len(widths)==1,"possible_formula_cells":formulas}

def _json(raw):
    value=bounded_json_loads(raw)
    if not isinstance(value,(dict,list)):
        raise Blocked("INVALID_EXPORT_JSON_ROOT")
    count=0
    stack=[iter((value,))]
    while stack:
        try:
            item=next(stack[-1])
        except StopIteration:
            stack.pop()
            continue
        count+=1
        if count>500000:
            raise Blocked("EXPORT_STRUCTURE_LIMIT")
        if isinstance(item,float) and not math.isfinite(item):
            raise Blocked("INVALID_EXPORT_JSON_NUMBER")
        if isinstance(item,(list,dict)):
            stack.append(iter(item.values() if isinstance(item,dict) else item))
    return {"structure":"JSON_PARSED","root_type":"object" if isinstance(value,dict) else "array",
            "top_level_items":len(value),"nodes":count}

def _zip(raw,verify_members=False):
    # No extraction. Optional bounded streaming read verifies archive member CRCs.
    with zipfile.ZipFile(io.BytesIO(raw),"r") as archive:
        members=archive.infolist()
        if len(members)>MAX_MEMBERS:
            raise Blocked("EXPORT_STRUCTURE_LIMIT")
        seen=set()
        expanded=0
        for member in members:
            name=member.orig_filename
            parts=name.replace("\\","/").rstrip("/").split("/")
            normalized="/".join(parts).casefold()
            if (not name or "\x00" in name or "\\" in name or name.startswith("/") or
                    any(part in ("",".","..") or ":" in part or part.endswith((".", " ")) for part in parts) or
                    normalized in seen or member.flag_bits & 1 or
                    stat.S_ISLNK(member.external_attr >> 16)):
                raise Blocked("UNSAFE_ZIP_MEMBER")
            if any(re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?",part) for part in parts):
                raise Blocked("UNSAFE_ZIP_MEMBER")
            seen.add(normalized)
            expanded+=member.file_size
            if expanded>MAX_EXPANDED or (member.file_size>1024*1024 and
                    member.file_size>max(1,member.compress_size)*200):
                raise Blocked("EXPORT_STRUCTURE_LIMIT")
        verified=0
        if verify_members:
            actual_total=0
            for member in members:
                if member.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED):
                    raise Blocked("UNSUPPORTED_ZIP_COMPRESSION")
                count=0
                crc=0
                with archive.open(member,"r") as stream:
                    while chunk:=stream.read(64*1024):
                        count+=len(chunk)
                        crc=zlib.crc32(chunk,crc)
                        actual_total+=len(chunk)
                        if count>member.file_size or actual_total>MAX_EXPANDED:
                            raise Blocked("EXPORT_STRUCTURE_LIMIT")
                if count!=member.file_size:
                    raise Blocked("ZIP_MEMBER_LENGTH_MISMATCH")
                if crc!=member.CRC:
                    raise Blocked("ZIP_MEMBER_CRC_MISMATCH")
                verified+=1
            if actual_total!=expanded:
                raise Blocked("ZIP_MEMBER_LENGTH_MISMATCH")
        return {"structure":"ZIP_MEMBER_READ_CRC_CHECKED" if verify_members else "ZIP_CENTRAL_DIRECTORY_ONLY",
                "members":len(members),"declared_uncompressed_bytes":expanded,
                "read_crc_checked_members":verified,"compressed_stream_end_verified":False,"member_contents_validated":False}

def check_export(filename,delimiter=",",verify_zip=False):
    if delimiter not in (",",";","\t"):
        raise Blocked("INVALID_EXPORT_DELIMITER")
    try:
        suffix,raw=_read_bound(filename)
        summary={".csv":lambda:_csv(raw,delimiter),".json":lambda:_json(raw),".zip":lambda:_zip(raw,verify_zip)}[suffix]()
    except Blocked:
        raise
    except (OSError,UnicodeError,ValueError,TypeError,RecursionError,csv.Error,zipfile.BadZipFile,NotImplementedError,RuntimeError,zlib.error,EOFError):
        raise Blocked("INVALID_OR_UNREADABLE_EXPORT") from None
    return {"status":"LOCAL_STRUCTURE_ONLY","format":suffix[1:],**summary,
            "report_identity":"UNVERIFIED","report_period":"UNVERIFIED",
            "report_completeness":"UNVERIFIED","import_compatibility":"NOT_RUN",
            "live_read_allowed":False,"live_write_allowed":False}