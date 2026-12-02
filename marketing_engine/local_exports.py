"""Bounded read-only inventory of an explicitly authorized export directory.

No archive extraction, provider calls, file writes, names, paths, hashes or
report contents in output. Identical bytes do not prove report completeness.
"""
import hashlib
import os
import re
import stat
from collections import Counter
from pathlib import Path
from .core import Blocked, private_path

SUFFIXES={".csv",".json",".zip",".aea",".xlsx",".pdf",".png",".jpg",".jpeg"}
SENSITIVE=re.compile(r"(?i)(oauth|credential|secret|token|password|api[-_ ]?key|^clients\.json$)")
MAX_FILES=500
MAX_FILE=64*1024*1024
MAX_TOTAL=256*1024*1024
MAX_DEPTH=4
# Nonblocking regular-file opens avoid hanging if an entry is replaced by a FIFO.
_READ_FLAGS = (os.O_RDONLY | getattr(os, 'O_BINARY', 0)
               | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))

def _unsafe(info):
    return (not stat.S_ISREG(info.st_mode) or bool(getattr(info,"st_file_attributes",0)&0x400)
            or info.st_nlink != 1)

def _identity(info):
    return info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns,info.st_nlink

def _same_open_file(expected, actual):
    # CPython Windows stat/fstat can disagree on ctime semantics. Compare
    # creation time across sources where both expose it; keep all same-source
    # change checks, handle path, inode, device, size, mtime and link checks.
    if os.name == "nt" and all(hasattr(i,"st_birthtime_ns") for i in (expected,actual)):
        def stamp(i):
            return i.st_dev,i.st_ino,i.st_size,i.st_mtime_ns,i.st_birthtime_ns,i.st_nlink
        return stamp(expected)==stamp(actual)
    return _identity(expected)==_identity(actual)


def _bound_path(stream, path):
    # Check the final path of the actual open file handle, not just the input path.
    if os.name == "nt":
        import ctypes
        import msvcrt
        from ctypes import wintypes
        fn=ctypes.WinDLL("kernel32",use_last_error=True).GetFinalPathNameByHandleW
        fn.argtypes=(wintypes.HANDLE,wintypes.LPWSTR,wintypes.DWORD,wintypes.DWORD)
        fn.restype=wintypes.DWORD
        buf=ctypes.create_unicode_buffer(32768)
        size=fn(msvcrt.get_osfhandle(stream.fileno()),buf,len(buf),0)
        if not 0<size<len(buf):
            raise Blocked("EXPORT_HANDLE_PATH_UNAVAILABLE")
        actual=buf.value
        if not actual.startswith("\\\\?\\") or actual.startswith("\\\\?\\UNC\\"):
            raise Blocked("EXPORT_NONLOCAL_HANDLE")
        actual=actual[4:]
    elif os.path.isdir("/proc/self/fd"):
        actual=os.readlink("/proc/self/fd/"+str(stream.fileno()))
    else:
        raise Blocked("EXPORT_HANDLE_PATH_UNAVAILABLE")
    if os.path.normcase(os.path.normpath(actual))!=os.path.normcase(os.path.normpath(str(path))):
        raise Blocked("EXPORT_HANDLE_PATH_MISMATCH")

def _directory_stamp(path, resolver=private_path):
    resolved=resolver(path)
    if resolved!=path:
        raise Blocked("EXPORT_DIRECTORY_CHANGED")
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
        raise Blocked("EXPORT_DIRECTORY_CHANGED")
    return _identity(info)

def _require_directory(path,expected,resolver=private_path):
    if _directory_stamp(path,resolver)!=expected:
        raise Blocked("EXPORT_DIRECTORY_CHANGED")

def _read_snapshot(path, limit, *, unsafe_code, changed_code, parent=None, resolver=private_path):
    """Bounded, read-only snapshot; private paths are required by default.

    The caller remains responsible for input type and any format-specific
    requirements (such as a quiescent database). Not a filesystem sandbox.
    """
    expected = path.lstat()
    if _unsafe(expected) or expected.st_size > limit:
        raise Blocked(unsafe_code)
    if parent is None:
        parent = _directory_stamp(path.parent, resolver)
    _require_directory(path.parent, parent, resolver)
    with os.fdopen(os.open(path, _READ_FLAGS), 'rb') as stream:
        first = os.fstat(stream.fileno())
        if _unsafe(first) or not _same_open_file(expected, first):
            raise Blocked(changed_code)
        _bound_path(stream, path)
        _require_directory(path.parent, parent, resolver)
        raw = stream.read(limit + 1)
        last = os.fstat(stream.fileno())
        _bound_path(stream, path)
        if (len(raw) != expected.st_size or len(raw) > limit
                or _unsafe(last) or _identity(last) != _identity(first)):
            raise Blocked(changed_code)
        if resolver(path) != path or _identity(path.lstat()) != _identity(expected):
            raise Blocked(changed_code)
        _require_directory(path.parent, parent, resolver)
    return raw


def _digest(path, expected):
    fd=os.open(path,_READ_FLAGS)
    with os.fdopen(fd,"rb") as stream:
        first=os.fstat(stream.fileno())
        if _unsafe(first) or not _same_open_file(expected,first):
            raise Blocked("EXPORT_CHANGED")
        _bound_path(stream,path)
        h=hashlib.sha256()
        length=0
        while chunk:=stream.read(1024*1024):
            length+=len(chunk)
            if length>MAX_FILE or length>expected.st_size:
                raise Blocked("EXPORT_CHANGED")
            h.update(chunk)
        _bound_path(stream,path)
        final=os.fstat(stream.fileno())
        if _unsafe(final):
            raise Blocked("EXPORT_CHANGED")
        if private_path(path)!=path or _identity(path.lstat())!=_identity(expected):
            raise Blocked("EXPORT_CHANGED")
        if length!=expected.st_size or _identity(first)!=_identity(final):
            raise Blocked("EXPORT_CHANGED")
        return h.digest()

def inventory_directory(directory, recursive=False, check_structure=False, verify_zip=False, delimiter=","):
    root=private_path(directory)
    if not root.is_dir():
        raise Blocked("EXPORT_DIRECTORY_REQUIRED")
    if verify_zip and not check_structure:
        raise Blocked("ZIP_CHECK_REQUIRES_STRUCTURE")
    if delimiter not in (",",";","\t"):
        raise Blocked("INVALID_EXPORT_DELIMITER")
    scanned=0
    structural=Counter()
    structure_formats=Counter()
    structure_errors=Counter()
    skipped=Counter()
    formats=Counter()
    seen=set()
    duplicate=0
    total=0
    candidates=0
    # This is not a filesystem sandbox; the owner must control the directory.
    # No filename disclosure or parsing untrusted payloads.
    root_stamp=_directory_stamp(root)
    pending=[(root,0,root_stamp)]
    visited=set()
    try:
        while pending:
            current,depth,expected=pending.pop()
            if current!=root and root not in current.parents:
                raise Blocked("EXPORT_DIRECTORY_OUTSIDE_ROOT")
            _require_directory(root,root_stamp)
            _require_directory(current,expected)
            key=expected[:2]
            if key in visited:
                skipped["UNSAFE_OR_NONREGULAR"]+=1
                continue
            visited.add(key)
            with os.scandir(current) as entries:
                for entry in entries:
                    _require_directory(root,root_stamp)
                    _require_directory(current,expected)
                    candidates+=1
                    if candidates>MAX_FILES:
                        raise Blocked("EXPORT_DIRECTORY_LIMIT")
                    suffix=Path(entry.name).suffix.lower()
                    if SENSITIVE.search(entry.name):
                        skipped["OUT_OF_SCOPE"]+=1
                        continue
                    try:
                        info=Path(entry.path).lstat()
                        if stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
                            skipped["UNSAFE_OR_NONREGULAR"]+=1
                            continue
                        if stat.S_ISDIR(info.st_mode):
                            if recursive and depth<MAX_DEPTH:
                                pending.append((Path(entry.path),depth+1,_identity(info)))
                            else:
                                skipped["DEPTH_LIMIT" if recursive else "OUT_OF_SCOPE"]+=1
                            continue
                        if suffix not in SUFFIXES:
                            skipped["OUT_OF_SCOPE"]+=1
                            continue
                        if _unsafe(info):
                            skipped["UNSAFE_OR_NONREGULAR"]+=1
                            continue
                        if info.st_size>MAX_FILE or total+info.st_size>MAX_TOTAL:
                            skipped["SIZE_LIMIT"]+=1
                            continue
                        path=private_path(entry.path)
                        if path.parent!=current:
                            skipped["UNSAFE_OR_NONREGULAR"]+=1
                            continue
                        total+=info.st_size
                        digest=_digest(path,info)
                    except FileNotFoundError:
                        skipped["CHANGED_DURING_SCAN"]+=1
                        continue
                    except OSError:
                        skipped["UNREADABLE"]+=1
                        continue
                    except Blocked as exc:
                        if str(exc) in {"EXPORT_CHANGED", "EXPORT_DIRECTORY_CHANGED"}:
                            skipped["CHANGED_DURING_SCAN"]+=1
                        elif str(exc) in {"EXPORT_HANDLE_PATH_UNAVAILABLE", "PRIVATE_PATH_UNAVAILABLE"}:
                            skipped["UNREADABLE"]+=1
                        else:
                            skipped["SECURITY_REJECTED"]+=1
                        continue
                    scanned+=1
                    formats[suffix[1:]]+=1
                    duplicate+=int(digest in seen)
                    seen.add(digest)
                    if check_structure:
                        if suffix not in (".csv",".json",".zip"):
                            structural["NOT_SUPPORTED"]+=1
                        else:
                            try:
                                # Delayed import avoids the shared read helper cycle.
                                from .export_check import check_export
                                _require_directory(root,root_stamp)
                                _require_directory(current,expected)
                                if _identity(path.lstat())!=_identity(info):
                                    raise Blocked("EXPORT_CHANGED")
                                result=check_export(path,delimiter,verify_zip)
                                if _identity(path.lstat())!=_identity(info):
                                    raise Blocked("EXPORT_CHANGED")
                                _require_directory(current,expected)
                                _require_directory(root,root_stamp)
                                structural["PARSED_OR_CRC_CHECKED"]+=1
                                structure_formats[result["structure"]]+=1
                                if suffix==".csv" and not result["uniform_width"]:
                                    structural["CSV_NONUNIFORM_WIDTH"]+=1
                                if result.get("possible_formula_cells",0):
                                    structural["CSV_FORMULA_WARNING_FILES"]+=1
                            except (Blocked,OSError) as exc:
                                structural["BLOCKED_OR_CHANGED"]+=1
                                allowed={"UNSUPPORTED_OR_SENSITIVE_EXPORT","UNSAFE_OR_OVERSIZE_EXPORT",
                                         "EXPORT_CHANGED","EXPORT_DIRECTORY_CHANGED",
                                         "EXPORT_STRUCTURE_LIMIT","INVALID_CSV","INVALID_EXPORT_JSON_ROOT",
                                         "INVALID_EXPORT_JSON_NUMBER","DUPLICATE_JSON_KEY",
                                         "UNSAFE_ZIP_MEMBER","UNSUPPORTED_ZIP_COMPRESSION",
                                         "ZIP_MEMBER_LENGTH_MISMATCH","ZIP_MEMBER_CRC_MISMATCH","INVALID_OR_UNREADABLE_EXPORT"}
                                code=str(exc) if isinstance(exc,Blocked) else ""
                                structure_errors[code if code in allowed else "OTHER_BLOCKED_OR_IO"]+=1
            _require_directory(current,expected)
            _require_directory(root,root_stamp)
    except OSError:
        raise Blocked("EXPORT_DIRECTORY_UNAVAILABLE") from None
    incomplete=any(count for reason,count in skipped.items() if reason!="OUT_OF_SCOPE")
    return {"status":"LOCAL_BYTE_AND_STRUCTURE_INVENTORY" if check_structure else "LOCAL_BYTE_INVENTORY_ONLY","scan_completeness":"PARTIAL" if incomplete else "SCANNED_CANDIDATES_ONLY",
            "scanned_files":scanned,"directories_scanned":len(visited),"recursive":bool(recursive),
            "unique_byte_sequences":len(seen),"duplicate_files":duplicate,
            "formats":dict(sorted(formats.items())),"skipped":dict(sorted(skipped.items())),
            **({"structure_counts":dict(sorted(structural.items())),
                "structure_formats":dict(sorted(structure_formats.items())),
                "structure_errors":dict(sorted(structure_errors.items())),
                "structure_completeness":"PARTIAL" if structural["BLOCKED_OR_CHANGED"] or structural["NOT_SUPPORTED"] or incomplete else "CHECKED_SUPPORTED_CANDIDATES",
                "zip_crc_requested":bool(verify_zip),"csv_delimiter":delimiter,
                "structure_scope":"STRUCTURE_ONLY_NOT_REPORT_OR_IMPORT_VALIDATION"} if check_structure else {}),
            "report_identity":"UNVERIFIED","report_period":"UNVERIFIED",
            "report_completeness":"UNVERIFIED","content_validated":False,
            "live_read_allowed":False,"live_write_allowed":False}
