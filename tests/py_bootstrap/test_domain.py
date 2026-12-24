import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from py_bootstrap.discovery import load
from py_bootstrap.errors import InvalidParamError, MissingParamsError
from py_bootstrap.plan import make_plan
from py_bootstrap.testing import BootstrapContractMixin, built

black = __import__("black") if find_spec("black") else None

REF = "ingot-grpcio/contract"

# a name and an rpc of usual lengths; black leaves their files as they are
SHORT = {"name": "order", "parent": "ingot_shop", "rpc": "get-order"}
DEEP = {"name": "demo-shop", "parent": "ingot_shop.api.orders", "rpc": "get-order"}
LONG = {
    "name": "payment-gateway-adapter",
    "parent": "ingot_shop.api",
    "rpc": "list-all-the-pending-orders-for-customer",
}


class DomainTestCase(BootstrapContractMixin, unittest.TestCase):
    DOMAIN = "ingot-grpcio"
    PARAMS = {REF: DEEP}


class FilesTestCase(unittest.TestCase):
    def test_the_package_of_the_contract_goes_into_its_parent(self) -> None:
        with built(REF, DEEP) as out:
            package = out / "ingot_shop/api/orders/demo_shop"
            self.assertTrue((package / "__init__.py").is_file())
            self.assertTrue((package / "v1/__init__.py").is_file())
            self.assertTrue((package / "v1/demo_shop.proto").is_file())

    def test_the_test_mirrors_the_parent_below_its_first_part(self) -> None:
        with built(REF, DEEP) as out:
            folder = out / "tests/api/orders/demo_shop"
            self.assertTrue((folder / "__init__.py").is_file())
            self.assertTrue((folder / "test_contract.py").is_file())

    def test_a_parent_of_one_part_puts_the_test_in_the_root_of_the_tests(self) -> None:
        with built(REF, SHORT) as out:
            self.assertTrue((out / "tests/order/test_contract.py").is_file())

    def test_the_test_names_the_package_of_the_contract(self) -> None:
        with built(REF, DEEP) as out:
            text = (out / "tests/api/orders/demo_shop/test_contract.py").read_text()
            self.assertIn('PACKAGE = "ingot_shop.api.orders.demo_shop.v1"', text)
            self.assertIn("class DemoShopContractTestCase", text)

    def test_the_generated_files_are_valid(self) -> None:
        for params in (SHORT, DEEP, LONG):
            with self.subTest(params=params), built(REF, params) as out:
                for path in sorted(out.rglob("*.py")):
                    compile(path.read_text(), str(path), "exec")

    def test_the_generated_files_of_usual_names_are_formatted(self) -> None:
        for params in (SHORT, DEEP):
            with self.subTest(params=params), built(REF, params) as out:
                for path in sorted(out.rglob("*.py")):
                    text = path.read_text()
                    for number, line in enumerate(text.splitlines(), 1):
                        self.assertLessEqual(len(line), 88, f"{path.name}:{number}")
                    if black is not None:
                        formatted = black.format_str(text, mode=black.Mode())
                        self.assertEqual(text, formatted, path.name)


class ProtoTestCase(unittest.TestCase):
    def test_the_proto_has_the_package_of_its_directory_and_v1(self) -> None:
        with built(REF, DEEP) as out:
            proto = out / "ingot_shop/api/orders/demo_shop/v1/demo_shop.proto"
            self.assertIn(
                "package ingot_shop.api.orders.demo_shop.v1;", proto.read_text()
            )

    def test_the_service_is_the_class_of_the_name_without_a_suffix(self) -> None:
        cases = (
            (SHORT, "service Order {"),
            (DEEP, "service DemoShop {"),
            (LONG, "service PaymentGatewayAdapter {"),
        )
        for params, line in cases:
            with self.subTest(params=params), built(REF, params) as out:
                text = next(out.rglob("*.proto")).read_text()
                self.assertIn(line, text)
                self.assertNotIn("Service", text)

    def test_the_rpc_has_its_request_and_response(self) -> None:
        cases = (
            (SHORT, "GetOrder"),
            (LONG, "ListAllThePendingOrdersForCustomer"),
        )
        for params, rpc in cases:
            with self.subTest(params=params), built(REF, params) as out:
                text = next(out.rglob("*.proto")).read_text()
                self.assertIn(f"rpc {rpc}({rpc}Request) returns ({rpc}Response)", text)
                self.assertIn(f"message {rpc}Request {{}}", text)
                self.assertIn(f"message {rpc}Response {{}}", text)

    def test_the_rpc_with_an_underscore_is_the_same_class(self) -> None:
        params = {**SHORT, "rpc": "get_order"}
        with built(REF, params) as out:
            self.assertIn("rpc GetOrder(", next(out.rglob("*.proto")).read_text())

    def test_the_service_has_one_rpc(self) -> None:
        with built(REF, SHORT) as out:
            self.assertEqual(next(out.rglob("*.proto")).read_text().count("rpc "), 1)

    def test_the_proto_compiles(self) -> None:
        for params in (SHORT, LONG):
            with self.subTest(params=params), built(REF, params) as out:
                proto = next(out.rglob("*.proto"))
                with tempfile.TemporaryDirectory() as target:
                    done = subprocess.run(
                        [
                            sys.executable,
                            "-m",
                            "grpc_tools.protoc",
                            f"-I{out}",
                            f"--python_out={target}",
                            f"--grpc_python_out={target}",
                            str(proto.relative_to(out)),
                        ],
                        capture_output=True,
                        text=True,
                    )
                self.assertEqual(done.returncode, 0, done.stderr)


class GeneratedTestTestCase(unittest.TestCase):
    def test_the_generated_test_passes_once_the_packages_are_there(self) -> None:
        with built(REF, SHORT) as out:
            # the folders the NEXT_STEPS ask for
            for folder in ("ingot_shop", "tests"):
                (out / folder / "__init__.py").touch()
            done = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    "tests",
                    "-t",
                    ".",
                ],
                cwd=out,
                capture_output=True,
                text=True,
            )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Ran 1 test", done.stderr)


class ParamsTestCase(unittest.TestCase):
    def test_the_rpc_is_required(self) -> None:
        params = {"name": "order", "parent": "ingot_shop"}
        with self.assertRaisesRegex(MissingParamsError, "rpc"):
            with built(REF, params):
                pass

    def test_the_parent_is_required(self) -> None:
        with self.assertRaisesRegex(MissingParamsError, "parent"):
            with built(REF, {"name": "order", "rpc": "get-order"}):
                pass

    def test_an_rpc_that_is_no_verb_and_subject_is_refused(self) -> None:
        for rpc in ("GetOrder", "get--order", "-get", "get order"):
            with self.subTest(rpc=rpc):
                with self.assertRaises(InvalidParamError):
                    with built(REF, {**SHORT, "rpc": rpc}):
                        pass


class NextStepsTestCase(unittest.TestCase):
    def test_the_next_steps_are_told_filled_in(self) -> None:
        for params in (SHORT, DEEP, LONG):
            with self.subTest(params=params), tempfile.TemporaryDirectory() as name:
                plan = make_plan(load(REF), Path(name), params)
                self.assertTrue(plan.next_steps)
                self.assertNotIn("@", "\n".join(plan.next_steps))

    def test_the_next_steps_name_the_proto_and_the_packages_to_make(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            plan = make_plan(load(REF), Path(name), DEEP)
        text = "\n".join(plan.next_steps)
        self.assertIn("ingot_shop/api/orders/demo_shop/v1/demo_shop.proto", text)
        self.assertIn("ingot_shop.api.orders.demo_shop", text)
        self.assertIn("A new package `ingot_shop.api.orders` needs", text)
