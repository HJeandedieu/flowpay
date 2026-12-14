import re


def demo_name(name, current):
    if not re.fullmatch(r"cashwater_demo_[a-z0-9_]{1,32}", name) or name == current:
        raise ValueError("Use a distinct explicit cashwater_demo_<name> target database.")
    return name
