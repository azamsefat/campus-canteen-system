import unittest

from app.repositories import ProductRepository, StudentRepository, OrderRepository
from app.services import CartService, CheckoutService
from helpers import DBTestCase


class ProductRepositoryTests(DBTestCase):
    def setUp(self):
        super().setUp()
        self.repo = ProductRepository(self.db)

    def test_all_returns_four_products_in_id_order(self):
        products = self.repo.all()
        self.assertEqual([p["id"] for p in products], [1, 2, 3, 4])
        self.assertEqual(products[0]["name"], "Cake")

    def test_get_existing_product(self):
        self.assertEqual(self.repo.get(2)["price"], 50.0)

    def test_get_missing_product_returns_none(self):
        self.assertIsNone(self.repo.get(999))

    def test_change_stock_increases_and_decreases(self):
        self.repo.change_stock(1, 5)
        self.assertEqual(self.repo.get(1)["stock"], 25)
        self.repo.change_stock(1, -10)
        self.assertEqual(self.repo.get(1)["stock"], 15)


class StudentRepositoryTests(DBTestCase):
    def test_get_existing_student(self):
        student = StudentRepository(self.db).get(1)
        self.assertEqual(student["name"], "Sample Student")
        self.assertEqual(student["card_balance"], 500.0)

    def test_get_missing_student_returns_none(self):
        self.assertIsNone(StudentRepository(self.db).get(999))


class OrderRepositoryTests(DBTestCase):
    def setUp(self):
        super().setUp()
        self.repo = OrderRepository(self.db)

    def _place_order(self, product_id, qty):
        CartService(self.db).add_item(1, product_id, qty)
        return CheckoutService(self.db).checkout(1)

    def test_history_empty_for_new_student(self):
        self.assertEqual(self.repo.history(1), [])

    def test_history_newest_first(self):
        first = self._place_order(4, 1)
        second = self._place_order(2, 1)
        ids = [o["id"] for o in self.repo.history(1)]
        self.assertEqual(ids, [second["order_id"], first["order_id"]])

    def test_history_only_returns_that_students_orders(self):
        self._place_order(4, 1)
        self.assertEqual(self.repo.history(2), [])

    def test_history_includes_items_of_each_order(self):
        # Regression test for the "0 item types" defect shown in the order-history page.
        CartService(self.db).add_item(1, 1, 2)
        CartService(self.db).add_item(1, 2, 1)
        CheckoutService(self.db).checkout(1)
        order = self.repo.history(1)[0]
        self.assertIn("items", order)
        self.assertEqual(len(order["items"]), 2)
        self.assertEqual({i["product_name"] for i in order["items"]}, {"Cake", "Coffee"})


if __name__ == "__main__":
    unittest.main()
