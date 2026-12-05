"""Print the Maya Chen demo without opening the web server or one.SJSU."""

from spartanplan.brain import new_session
from spartanplan.documents import load_sample_documents
from spartanplan.preferences import DEFAULT_PREFERENCES
from spartanplan.simulate import drive


def main() -> None:
    state = new_session("demo-cli")
    drive(
        state,
        {
            "type": "start",
            "documents": load_sample_documents(),
            "preferences": dict(DEFAULT_PREFERENCES),
            "mode": "mock",
        },
    )
    print(f"Phase: {state['phase']}")
    print("Routes: " + " -> ".join(state["routes"]))
    print()
    for item in state["timeline"]:
        print(f"[{item['agent']}] {item['text']}")
    print()
    for schedule in state["schedules"]:
        print(f"{schedule['rank']}. {schedule['title']} — {schedule['units']} units, {schedule['campus_day_count']} campus days")
        for meeting in schedule["meetings"]:
            days = ", ".join(meeting["days"]) if meeting["days"] else "online"
            clock = f" {meeting['start']}-{meeting['end']}" if meeting.get("start") else ""
            print(f"   {meeting['course_id']} {meeting['component']} {meeting['section']} #{meeting['class_number']} {days}{clock} {meeting['instructor']}")
        print()


if __name__ == "__main__":
    main()
