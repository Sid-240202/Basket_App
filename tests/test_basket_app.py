import os
from datetime import date
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.orm import sessionmaker

from basket_app.pipeline import DataCleaner, DataLoader
from supabase_test_support import configure_test_database, reset_test_database


class BasketRepositoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.base, cls.engine = configure_test_database()
        from basket_app.repositories import BasketRepository

        cls.repository_type = BasketRepository

    @classmethod
    def tearDownClass(cls) -> None:
        reset_test_database(cls.engine, cls.base, create_schema=False)
        cls.engine.dispose()

    def setUp(self) -> None:
        reset_test_database(self.engine, self.base, create_schema=True)
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.csv_path = self.root / "sample.csv"
        self.csv_path.write_text(
            "Member_number,Date,itemDescription\n"
            "1001,01-01-2015, Whole Milk \n"
            "1001,01-01-2015,whole milk\n"
            "1001,01-01-2015,bread\n"
            "1002,02-01-2015,bread\n"
            "bad,not-a-date, \n",
            encoding="utf-8",
        )
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.session = self.session_factory()
        self.repository = self.repository_type(self.session)

    def tearDown(self) -> None:
        self.session.close()
        self.temporary_directory.cleanup()

    def _import_sample(self):
        rows = DataLoader().load(self.csv_path)
        cleaned = DataCleaner().clean(rows)
        self.repository.replace_dataset(cleaned.items)
        return cleaned

    def test_import_normalizes_names_and_preserves_repeated_rows_as_quantity(self) -> None:
        result = self._import_sample()
        self.assertEqual((result.source_rows, result.rejected_rows, result.repeated_rows), (5, 1, 1))
        records = self.repository.filtered_records(member_number=1001)
        milk = next(row for row in records if row["item_name"] == "whole milk")
        self.assertEqual(milk["quantity"], 2)
        self.assertEqual(len(records), 2)

    def test_read_only_sql_examples_run_against_the_imported_data(self) -> None:
        self._import_sample()
        result = self.repository.run_sql_example("popular-items")
        self.assertIn("SELECT", result["sql"])
        self.assertEqual(result["rows"][0]["item_name"], "bread")
        with self.assertRaises(LookupError):
            self.repository.run_sql_example("drop-table")

    def test_graph_recommends_items_sharing_the_most_baskets(self) -> None:
        self._import_sample()
        recommendations = self.repository.item_graph().recommend("bread")
        self.assertEqual(recommendations, [("whole milk", 1)])

    def test_common_pairs_returns_item_names_and_distinct_basket_count(self) -> None:
        self._import_sample()
        pairs = self.repository.common_pairs()
        self.assertEqual(len(pairs), 1)
        self.assertEqual(
            {pairs[0]["item_a"], pairs[0]["item_b"]}, {"bread", "whole milk"}
        )
        self.assertEqual(pairs[0]["baskets_together"], 1)

    def test_crud_and_filters(self) -> None:
        self._import_sample()

        self.repository.add_purchase(1003, date(2015, 3, 1), "Apples", 1)
        self.repository.add_purchase(1003, date(2015, 3, 1), "Apples", 1)
        rows = self.repository.filtered_records(
            member_number=1003, start_date=date(2015, 3, 1), min_basket_size=2
        )
        self.assertEqual(rows[0]["quantity"], 2)
        self.repository.set_quantity(rows[0]["transaction_id"], rows[0]["item_id"], 3)
        self.assertEqual(self.repository.filtered_records(member_number=1003)[0]["quantity"], 3)
        self.repository.delete_purchase(rows[0]["transaction_id"], rows[0]["item_id"])
        self.assertEqual(self.repository.filtered_records(member_number=1003), [])

    def test_empty_import_does_not_delete_existing_rows(self) -> None:
        self._import_sample()
        with self.assertRaisesRegex(ValueError, "No valid basket rows"):
            self.repository.replace_dataset([])
        self.assertEqual(self.repository.summary()["records"], 4)

    def test_item_filter_binds_a_name_containing_an_apostrophe(self) -> None:
        self._import_sample()
        name = "baker's bread"
        self.repository.add_purchase(1003, date(2015, 3, 1), name, 1)
        observed = []

        def capture_statement(conn, cursor, statement, parameters, context, executemany):
            observed.append((statement, parameters))

        event.listen(self.engine, "before_cursor_execute", capture_statement)
        try:
            records = self.repository.filtered_records(item_name=name)
        finally:
            event.remove(self.engine, "before_cursor_execute", capture_statement)

        self.assertEqual([row["item_name"] for row in records], [name])
        (statement, parameters), = observed
        self.assertNotIn(name, statement)
        self.assertIn(name, parameters.values())
        self.assertEqual(self.repository.summary()["records"], 5)

BasketRepositoryTests = unittest.skipUnless(
    os.getenv("SUPABASE_TEST_DB_URL"),
    "Set SUPABASE_TEST_DB_URL to a dedicated Supabase test project.",
)(BasketRepositoryTests)


class DataPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_loader_rejects_missing_required_columns(self) -> None:
        bad_csv = self.root / "bad.csv"
        bad_csv.write_text("member,date,item\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "missing required columns"):
            DataLoader().load(bad_csv)

    def test_invalid_date_is_rejected(self) -> None:
        result = DataCleaner().clean(
            [{"Member_number": "1", "Date": "31-02-2015", "itemDescription": "milk"}]
        )
        self.assertEqual(result.rejected_rows, 1)
        self.assertEqual(result.items, [])


if __name__ == "__main__":
    unittest.main()
