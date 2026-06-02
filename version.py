# health_rag_v6/version.py
# Single source of truth for the application semantic version (v5.1 modular release).

"""
version
=======

The application is the modular v5.1 release that physically lives inside the
``health_rag_v6/`` directory (the historical scaffold of the v6 family). The
directory name is a deployment artefact; ``APPLICATION_VERSION`` is the public
contract surfaced via ``/api/status`` and ``/api/health``.

Public API
----------
- ``APPLICATION_VERSION`` — semantic version string ("5.1.0").
- ``MODULE_PATH_NAME`` — deployment directory name ("health_rag_v6").

Invariants
----------
- ``APPLICATION_VERSION`` is the only place to bump the user-visible release.
- ``MODULE_PATH_NAME`` is informational only; renames must update this constant.

Example
-------
    from version import APPLICATION_VERSION
    print(APPLICATION_VERSION)  # "5.1.0"
"""

APPLICATION_VERSION: str = "5.1.0"
MODULE_PATH_NAME: str = "health_rag_v6"
