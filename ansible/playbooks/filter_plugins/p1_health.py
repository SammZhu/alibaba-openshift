"""Control-plane checks fail closed on absent or ambiguous conditions."""


def healthy(snapshot, operators):
    items = snapshot.get("items", [])
    if sorted(item["metadata"]["name"] for item in items) != sorted(operators):
        return False
    required = {"Available": "True", "Progressing": "False", "Degraded": "False"}
    for item in items:
        conditions = item.get("status", {}).get("conditions", [])
        for key, value in required.items():
            if [c.get("status") for c in conditions if c.get("type") == key] != [value]:
                return False
    return True


class FilterModule:
    def filters(self):
        return {"p1_healthy": healthy}
