import os


def _resolve_with_existing_ancestor(path: str) -> str:
    """
    Resolves symlinks/junctions even if the final file or leaf subdirectories do not exist yet,
    by resolving the nearest existing ancestor with os.path.realpath().
    """
    abs_path = os.path.abspath(os.path.normpath(path))
    if os.path.exists(abs_path):
        return os.path.realpath(abs_path)

    missing_parts = []
    curr = abs_path
    while True:
        parent = os.path.dirname(curr)
        if parent == curr:
            # Reached filesystem root
            resolved_base = os.path.realpath(curr)
            break
        missing_parts.append(os.path.basename(curr))
        curr = parent
        if os.path.exists(curr):
            resolved_base = os.path.realpath(curr)
            break

    missing_parts.reverse()
    return os.path.normpath(os.path.join(resolved_base, *missing_parts)) if missing_parts else resolved_base


def resolve_within_workspace(raw_path: str, workspace_root: str) -> str:
    """
    Resolves `raw_path` relative to `workspace_root` (or validates it if already absolute)
    and guarantees that the real, symlink-resolved path stays strictly inside `workspace_root`.
    Raises ValueError if the target escapes the workspace.
    """
    if not workspace_root:
        raise ValueError("Workspace root is not configured.")

    real_root = os.path.realpath(os.path.abspath(os.path.normpath(workspace_root)))

    if not raw_path or raw_path == ".":
        return real_root

    candidate = raw_path if os.path.isabs(raw_path) else os.path.join(real_root, raw_path)
    real_target = _resolve_with_existing_ancestor(candidate)

    try:
        common = os.path.commonpath([os.path.normcase(real_root), os.path.normcase(real_target)])
    except ValueError:
        # Different drives on Windows (e.g. C:\ vs D:\)
        raise ValueError(f"Access denied: path '{raw_path}' is outside workspace '{workspace_root}'.")

    if common != os.path.normcase(real_root):
        raise ValueError(f"Access denied: path '{raw_path}' escapes workspace '{workspace_root}'.")

    return real_target
