from services.ai_gateway import generate_file_change_response


def role_from_prompt(task: str) -> str:
    lowered = task.lower()
    first_line = lowered.splitlines()[0] if lowered.splitlines() else lowered
    identity_text = first_line
    if "you are the " not in identity_text:
        identity_text = lowered[:300]

    if "you are the frontend agent" in identity_text:
        return "frontend"
    if "you are the backend agent" in identity_text:
        return "backend"
    if "you are the database builder agent" in identity_text:
        return "database_builder"
    if "you are the database agent" in identity_text:
        return "database"
    if "you are the senior fullstack engineer" in identity_text or "you are the fullstack agent" in identity_text:
        return "fullstack"
    if "you are the designer agent" in identity_text:
        return "designer"
    return "developer"


def developer_agent(task: str) -> str:
    return generate_file_change_response(role_from_prompt(task), task)
