"""Read-only Windows CNG provider capability probe; never creates or opens keys.

A provider-reported hardware flag and algorithm availability do not prove
TPM-backed key provenance, attestation, owner authority or independent isolation.
No key material, device identifiers, credentials, network or live permissions.
"""
import ctypes
import json
import sys

PROVIDER = "Microsoft Platform Crypto Provider"
ALGORITHMS = ("ECDSA_P256", "RSA")


def status_code(value):
    return format(value & 0xffffffff, "08x")


def probe(api):
    """Query an injected provider API. Success means capability discovery only."""
    result = {
        "provider": PROVIDER, "hardware_reported": False,
        "software_reported": False, "algorithm_status": {},
        "key_created": False, "attestation_verified": False,
        "independent_owner_control_verified": False,
        "live_acceptance": False, "status": "CAPABILITY_UNAVAILABLE",
    }
    rc, handle = api.open(PROVIDER)
    result["open_status"] = status_code(rc)
    if rc != 0:
        return result
    try:
        rc, flags = api.implementation(handle)
        result["implementation_status"] = status_code(rc)
        if rc == 0 and type(flags) is int:
            result["hardware_reported"] = bool(flags & 1)
            result["software_reported"] = bool(flags & 2)
        # Use flags=0 for this non-key capability query: certain Platform
        # Crypto Provider implementations reject NCRYPT_SILENT_FLAG.
        result["algorithm_status"] = {
            name: status_code(api.supports(handle, name)) for name in ALGORITHMS
        }
    finally:
        result["free_status"] = status_code(api.free(handle))
    if (result["hardware_reported"] and not result["software_reported"]
            and result["algorithm_status"]["ECDSA_P256"] == "00000000"
            and result["free_status"] == "00000000"):
        result["status"] = "P256_PROVIDER_REPORTED_ONLY"
    return result


class WindowsCng:
    def __init__(self):
        from ctypes import wintypes as w
        self.w = w
        self.dll = ctypes.WinDLL("ncrypt.dll")
        self._open = self.dll.NCryptOpenStorageProvider
        self._open.argtypes = [ctypes.POINTER(ctypes.c_void_p), w.LPCWSTR, w.DWORD]
        self._open.restype = w.LONG
        self._property = self.dll.NCryptGetProperty
        self._property.argtypes = [ctypes.c_void_p, w.LPCWSTR, ctypes.c_void_p,
                                   w.DWORD, ctypes.POINTER(w.DWORD), w.DWORD]
        self._property.restype = w.LONG
        self._supports = self.dll.NCryptIsAlgSupported
        self._supports.argtypes = [ctypes.c_void_p, w.LPCWSTR, w.DWORD]
        self._supports.restype = w.LONG
        self._free = self.dll.NCryptFreeObject
        self._free.argtypes = [ctypes.c_void_p]
        self._free.restype = w.LONG

    def open(self, name):
        handle = ctypes.c_void_p()
        return self._open(ctypes.byref(handle), name, 0), handle

    def implementation(self, handle):
        flags, size = self.w.DWORD(), self.w.DWORD()
        rc = self._property(handle, "Impl Type", ctypes.byref(flags),
                            ctypes.sizeof(flags), ctypes.byref(size), 0)
        return rc, flags.value if size.value == ctypes.sizeof(flags) else None

    def supports(self, handle, name):
        return self._supports(handle, name, 0)

    def free(self, handle):
        return self._free(handle)


def main():
    result = {"status": "CAPABILITY_UNAVAILABLE", "key_created": False,
              "attestation_verified": False, "independent_owner_control_verified": False,
              "live_acceptance": False}
    if sys.platform == "win32":
        try:
            result = probe(WindowsCng())
        except (OSError, AttributeError, ValueError, TypeError):
            pass
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "P256_PROVIDER_REPORTED_ONLY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
