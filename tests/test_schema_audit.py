from price_control.schema_audit import LEGACY_TABLES, differences
from price_control.storage import Base


class Inspector:
    def __init__(self, tables):
        self.tables = tables

    def get_table_names(self):
        return list(self.tables)

    def get_columns(self, name):
        return self.tables[name]

    def get_unique_constraints(self, name):
        if name == "price_batches":
            return [{"column_names": ["fingerprint"]}]
        return []

    def get_indexes(self, name):
        return []


def test_partial_legacy_schema_is_rejected():
    complete = {
        name: [{"name": column.name} for column in Base.metadata.tables[name].columns]
        for name in LEGACY_TABLES
    }
    assert differences(Inspector(complete)) == []
    broken = {name: columns for name, columns in complete.items() if name != "price_checks"}
    found = differences(Inspector(broken))
    assert any("price_checks" in item for item in found)
