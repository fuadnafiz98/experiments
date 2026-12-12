import ai


@ai.tool(require_approval=True)
async def delete_file(path: str) -> str:
    """Delete a file (needs approval)."""
    return f"deleted {path}"
