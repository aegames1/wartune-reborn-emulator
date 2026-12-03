"""Historical synthesis balance shared by the server and client export."""
from collections.abc import Mapping


def restored_level(row: Mapping[str, str]) -> bool:
    # Turkish recipe 219 unlocked at 30; English raised only this recipe to 46.
    return (
        row.get("Id") == "219"
        and row.get("Types") == "2"
        and row.get("Material1") == "2120043"
        and row.get("NewMaterial") == "208020"
        and row.get("NeedMinLevel") == "46"
    )
