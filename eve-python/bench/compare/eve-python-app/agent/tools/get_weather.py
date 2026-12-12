async def get_weather(city: str) -> dict:
    """Current weather for a city."""
    # A stand-in: a real agent calls a weather API here.
    table = {"oslo": 4, "lisbon": 19, "tokyo": 13, "dhaka": 27}
    return {"city": city, "temperature_c": table.get(city.lower(), 20), "conditions": "clear"}
