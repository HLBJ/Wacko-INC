from services.ai_gateway import generate_file_change_response


def role_from_prompt(task: str) -> str:
    from agents.registry import AGENT_PROFILES

    lowered = task.lower()
    first_line = lowered.splitlines()[0] if lowered.splitlines() else lowered
    identity_text = first_line
    if "you are the " not in identity_text:
        identity_text = lowered[:300]

    # Longest name first so "Database Builder Agent" matches before the "Database Agent" substring.
    candidates = sorted(
        ((key, profile["name"].lower()) for key, profile in AGENT_PROFILES.items() if profile["handler"] is developer_agent),
        key=lambda pair: -len(pair[1]),
    )
    for key, name_lower in candidates:
        if f"you are the {name_lower}" in identity_text:
            return key
    if "you are the senior fullstack engineer" in identity_text:
        return "fullstack"
    return "developer"


def developer_agent(task: str) -> str:
    return generate_file_change_response(role_from_prompt(task), task)
