def hours(minutes):
    return f"{minutes // 60}:{minutes % 60:02d}"


def entry_line(entry):
    note = f"  {entry['note']}" if entry.get("note") else ""
    return f"{entry['id']:>3}  {entry['date']}  {entry['project']}  {hours(entry['minutes'])}{note}"


def table(rows):
    name = max(len(k) for k, _ in rows)
    time = max(len(hours(m)) for _, m in rows)
    return "\n".join(f"{k:<{name}}  {hours(m):>{time}}" for k, m in rows)
