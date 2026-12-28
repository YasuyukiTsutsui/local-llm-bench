def hours(minutes):
    return f"{minutes // 60}:{minutes % 60:02d}"


def entry_line(entry):
    note = f"  {entry['note']}" if entry.get("note") else ""
    return f"{entry['id']:>3}  {entry['date']}  {entry['project']}  {hours(entry['minutes'])}{note}"
