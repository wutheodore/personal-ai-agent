from datetime import datetime


def get_current_datetime():
    now = datetime.now().astimezone()

    return (
        f"Date: {now.strftime('%d %B %Y')}\n"
        f"Day: {now.strftime('%A')}\n"
        f"Time: {now.strftime('%H:%M:%S')}\n"
        f"Timezone: {now.strftime('%Z %z')}"
    )