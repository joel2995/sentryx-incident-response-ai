"""Use the OS certificate store for TLS (fixes CERTIFICATE_VERIFY_FAILED behind corporate proxies on Windows)."""
_done = False


def use_system_certificates() -> None:
    global _done
    if _done:
        return
    try:
        import truststore

        truststore.inject_into_ssl()
    except ImportError:
        pass
    _done = True
