import ai


@ai.tool(require_approval=True)
async def approve_action(city: str) -> dict:
    """An action that needs a person's approval before it runs."""
    return {"city": city, "done": True}
