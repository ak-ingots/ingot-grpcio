import shutil
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from py_bootstrap.discovery import load
from py_bootstrap.errors import (
    BootstrapError,
    InvalidParamError,
    MissingParamsError,
    UnknownParamError,
)
from py_bootstrap.plan import make_plan
from py_bootstrap.testing import BootstrapContractMixin, built

black = __import__("black") if find_spec("black") else None

REF = "ingot-grpcio/contract"
SERVICER = "ingot-grpcio/servicer"
EP_REF = "ingot-grpcio/error-policy"
PJ_REF = "ingot-grpcio/project"

# a name and an rpc of usual lengths; black leaves their files as they are
SHORT = {"name": "order", "parent": "ingot_shop", "rpc": "get-order"}
DEEP = {"name": "demo-shop", "parent": "ingot_shop.api.orders", "rpc": "get-order"}
LONG = {
    "name": "payment-gateway-adapter",
    "parent": "ingot_shop.api",
    "rpc": "list-all-the-pending-orders-for-customer",
}


PROJECT = "ingot_shop.project.ShopProject"
SV_SHORT = {
    "name": "order",
    "parent": "ingot_shop.grpc",
    "contract": "ingot_shop.api.order.v1",
    "rpc": "get-order",
    "project": PROJECT,
    "unit": "orders",
}
SV_DEEP = {
    "name": "demo-shop",
    "parent": "ingot_shop.contrib.transports.grpcio",
    "contract": "ingot_shop.api.demo_shop.v1",
    "rpc": "get-order",
    "project": PROJECT,
    "unit": "orders",
}
SV_LONG = {
    "name": "payment-gateway-adapter",
    "parent": "ingot_shop.contrib.transports.grpcio",
    "contract": "ingot_shop.api.payment_gateway_adapter.v1",
    "rpc": "list-all-the-pending-orders-for-customer",
    "project": "ingot_shop.contrib.shop.project.PaymentShopProject",
    "unit": "payment_orders",
}


EP_USUAL = {
    "name": "demo-shop",
    "parent": "ingot_shop.orders",
    "exception": "ingot_shop.errors.DemoShopError",
    "error_domain": "shop.example.com",
}

PJ_PACKAGE = {"name": "demo-shop", "parent": "shop"}
PJ_FLAT: dict[str, str] = {}
PJ_ONE = {"name": "shop"}
PJ_LONG = {"name": "payment-gateway-adapter", "parent": "ingot_shop.contrib"}


class DomainTestCase(BootstrapContractMixin, unittest.TestCase):
    DOMAIN = "ingot-grpcio"
    PARAMS = {REF: DEEP, SERVICER: SV_DEEP, EP_REF: EP_USUAL, PJ_REF: PJ_PACKAGE}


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


class ContractSharedParamsTestCase(unittest.TestCase):
    """The contract keeps working on the RpcParams it shares with the servicer."""

    def test_the_contract_still_builds_its_rpc_class_from_the_shared_params(
        self,
    ) -> None:
        with built(REF, SHORT) as out:
            text = (out / "ingot_shop/order/v1/order.proto").read_text()
        self.assertIn("rpc GetOrder(GetOrderRequest) returns (GetOrderResponse)", text)

    def test_the_contract_does_not_ask_for_the_params_of_the_servicer(self) -> None:
        for key in ("contract", "project", "unit"):
            self.assertNotIn(key, SHORT)
        with built(REF, SHORT):
            pass


class ServicerFilesTestCase(unittest.TestCase):
    def test_the_module_goes_into_its_parent(self) -> None:
        cases = (
            (SV_SHORT, "ingot_shop/grpc/order.py"),
            (SV_DEEP, "ingot_shop/contrib/transports/grpcio/demo_shop.py"),
        )
        for params, path in cases:
            with self.subTest(params=params), built(SERVICER, params) as out:
                self.assertTrue((out / path).is_file())

    def test_the_test_mirrors_the_parent_below_its_first_part(self) -> None:
        cases = (
            (SV_SHORT, "tests/grpc/test_order.py"),
            (SV_DEEP, "tests/contrib/transports/grpcio/test_demo_shop.py"),
        )
        for params, path in cases:
            with self.subTest(params=params), built(SERVICER, params) as out:
                self.assertTrue((out / path).is_file())

    def test_a_parent_of_one_part_puts_the_test_in_the_root_of_the_tests(self) -> None:
        with built(SERVICER, {**SV_SHORT, "parent": "ingot_shop"}) as out:
            self.assertTrue((out / "ingot_shop/order.py").is_file())
            self.assertTrue((out / "tests/test_order.py").is_file())

    def test_no_other_file_is_made(self) -> None:
        with built(SERVICER, SV_DEEP) as out:
            files = sorted(
                str(p.relative_to(out)) for p in out.rglob("*") if p.is_file()
            )
        self.assertEqual(
            files,
            [
                "ingot_shop/contrib/transports/grpcio/demo_shop.py",
                "tests/contrib/transports/grpcio/test_demo_shop.py",
            ],
        )


class ServicerContentTestCase(unittest.TestCase):
    def module(self, params: dict[str, str]) -> str:
        with built(SERVICER, params) as out:
            return next(out.glob("ingot_shop/**/*.py")).read_text()

    def test_the_servicer_is_the_class_of_the_name_over_the_stub_servicer(self) -> None:
        cases = (
            (
                SV_SHORT,
                "class OrderServicer(GrpcServicer, order_pb2_grpc.OrderServicer):",
            ),
            (
                SV_DEEP,
                "class DemoShopServicer(GrpcServicer, "
                "demo_shop_pb2_grpc.DemoShopServicer):",
            ),
            (
                SV_LONG,
                "class PaymentGatewayAdapterServicer(",
            ),
        )
        for params, line in cases:
            with self.subTest(params=params):
                self.assertIn(line, self.module(params))

    def test_the_servicer_is_not_named_after_a_service_suffix_of_the_contract(
        self,
    ) -> None:
        self.assertNotIn("ServiceServicer", self.module(SV_SHORT))

    def test_the_binding_names_the_service_by_its_stub_and_servicer(self) -> None:
        cases = (
            (SV_SHORT, "class OrderGrpcBinding:", "order_pb2_grpc.OrderStub"),
            (SV_DEEP, "class DemoShopGrpcBinding:", "demo_shop_pb2_grpc.DemoShopStub"),
        )
        for params, header, stub in cases:
            with self.subTest(params=params):
                text = self.module(params)
                self.assertIn(header, text)
                self.assertIn(f"GrpcService({stub}, ", text)
                self.assertIn("Servicer)", text)

    def test_the_rpc_is_the_method_of_its_class_running_its_operation(self) -> None:
        text = self.module(SV_SHORT)
        self.assertIn("async def GetOrder(", text)
        self.assertIn("request: GetOrderRequest", text)
        self.assertIn("-> GetOrderResponse:", text)
        self.assertIn("self.project.orders.op_get_order", text)
        self.assertIn("await self.run_operation(", text)
        self.assertIn("return GetOrderResponse()", text)

    def test_the_rpc_overrides_the_stub(self) -> None:
        self.assertIn("@t.override\n    async def GetOrder(", self.module(SV_SHORT))

    def test_the_operation_is_named_after_the_rpc_with_underscores(self) -> None:
        for rpc in ("get-order", "get_order"):
            with self.subTest(rpc=rpc):
                text = self.module({**SV_SHORT, "rpc": rpc})
                self.assertIn(".op_get_order", text)
                self.assertNotIn("op_get-order", text)

    def test_the_unit_and_the_rpc_of_a_long_case_are_used(self) -> None:
        text = self.module(SV_LONG)
        self.assertIn(
            "self.project.payment_orders.op_list_all_the_pending_orders", text
        )
        self.assertIn("async def ListAllThePendingOrdersForCustomer(", text)

    def test_the_imports_name_the_generated_code_of_the_contract(self) -> None:
        text = self.module(SV_DEEP)
        self.assertIn(
            "from ingot_shop.api.demo_shop.v1 import demo_shop_pb2_grpc", text
        )
        self.assertIn("from ingot_shop.api.demo_shop.v1.demo_shop_pb2 import", text)
        self.assertIn("GetOrderRequest", text)
        self.assertIn("GetOrderResponse", text)
        self.assertIn("from ingot_grpcio.grpc.services import", text)
        self.assertIn("GrpcService", text)
        self.assertIn("GrpcServicer", text)
        self.assertIn("from grpc import aio", text)

    def test_the_project_is_annotated_under_type_checking_only(self) -> None:
        text = self.module(SV_SHORT)
        self.assertIn("if t.TYPE_CHECKING:", text)
        self.assertIn("from ingot_shop.project import ShopProject", text)
        self.assertIn('project: "ShopProject"', text)
        # not imported at run time: the module of the project imports the servicer
        top = text.split("if t.TYPE_CHECKING:")[0]
        self.assertNotIn("ShopProject", top)

    def test_the_test_imports_the_binding_from_the_module(self) -> None:
        with built(SERVICER, SV_DEEP) as out:
            text = (
                out / "tests/contrib/transports/grpcio/test_demo_shop.py"
            ).read_text()
        self.assertIn(
            "from ingot_shop.contrib.transports.grpcio.demo_shop import", text
        )
        self.assertIn("DemoShopGrpcBinding", text)
        self.assertIn("class DemoShopServicerTestCase", text)


class ServicerFormatTestCase(unittest.TestCase):
    def test_the_generated_files_are_valid(self) -> None:
        for params in (SV_SHORT, SV_DEEP, SV_LONG):
            with self.subTest(params=params), built(SERVICER, params) as out:
                for path in sorted(out.rglob("*.py")):
                    compile(path.read_text(), str(path), "exec")

    def test_the_generated_files_of_usual_names_are_formatted(self) -> None:
        for params in (SV_SHORT, SV_DEEP):
            with self.subTest(params=params), built(SERVICER, params) as out:
                for path in sorted(out.rglob("*.py")):
                    text = path.read_text()
                    for number, line in enumerate(text.splitlines(), 1):
                        self.assertLessEqual(len(line), 88, f"{path.name}:{number}")
                    if black is not None:
                        formatted = black.format_str(text, mode=black.Mode())
                        self.assertEqual(text, formatted, path.name)


class ServicerGeneratedTestTestCase(unittest.TestCase):
    def test_the_generated_test_passes_once_the_code_of_the_contract_is_there(
        self,
    ) -> None:
        params = {**SV_SHORT, "parent": "ingot_shop.grpc"}
        with (
            built(SERVICER, params) as out,
            built(
                REF,
                {
                    "name": "order",
                    "parent": "ingot_shop.api",
                    "rpc": "get-order",
                },
            ) as contract,
        ):
            shutil.copytree(contract, out, dirs_exist_ok=True)
            done = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grpc_tools.protoc",
                    f"-I{out}",
                    f"--python_out={out}",
                    f"--grpc_python_out={out}",
                    "ingot_shop/api/order/v1/order.proto",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            for folder in ("ingot_shop", "ingot_shop/grpc", "tests", "tests/grpc"):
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


class ServicerParamsTestCase(unittest.TestCase):
    def test_a_missing_param_is_named(self) -> None:
        for key in ("contract", "project", "unit", "parent", "rpc", "name"):
            with self.subTest(key=key):
                params = {k: v for k, v in SV_SHORT.items() if k != key}
                with self.assertRaisesRegex(MissingParamsError, key):
                    with built(SERVICER, params):
                        pass

    def test_a_bad_value_is_refused(self) -> None:
        cases = (
            ("contract", "Ingot_Shop.api.v1"),
            ("contract", "ingot_shop..v1"),
            ("contract", "ingot-shop.v1"),
            ("project", "ShopProject"),
            ("project", "ingot_shop.project.shopProject"),
            ("project", "ingot_shop.project."),
            ("unit", "Orders"),
            ("unit", "orders-unit"),
            ("unit", "orders.sub"),
            ("parent", "ingot-shop.grpc"),
            ("parent", "Ingot_shop"),
            ("rpc", "GetOrder"),
            ("rpc", "get--order"),
        )
        for key, value in cases:
            with self.subTest(key=key, value=value):
                with self.assertRaises(InvalidParamError):
                    with built(SERVICER, {**SV_SHORT, key: value}):
                        pass

    def test_a_parent_that_shadows_the_package_grpc_is_refused(self) -> None:
        # a package `grpc` at the root of the project hides grpcio from its own
        # module, which imports `from grpc import aio`
        for parent in ("grpc", "grpc.transports"):
            with self.subTest(parent=parent):
                with self.assertRaises(InvalidParamError):
                    with built(SERVICER, {**SV_SHORT, "parent": parent}):
                        pass


class ServicerNextStepsTestCase(unittest.TestCase):
    def steps(self, params: dict[str, str]) -> str:
        with tempfile.TemporaryDirectory() as name:
            plan = make_plan(load(SERVICER), Path(name), params)
        return "\n".join(plan.next_steps)

    def test_the_next_steps_are_told_filled_in(self) -> None:
        for params in (SV_SHORT, SV_DEEP, SV_LONG):
            with self.subTest(params=params):
                text = self.steps(params)
                self.assertTrue(text)
                self.assertNotIn("@", text)

    def test_the_next_steps_name_what_is_left_to_wire(self) -> None:
        text = self.steps(SV_DEEP)
        self.assertIn("make proto", text)
        self.assertIn("op_get_order", text)
        self.assertIn("orders", text)
        self.assertIn("DemoShopGrpcBinding", text)
        self.assertIn("Cannot infer value of type parameter", text)
        self.assertIn("ParametersType", text)
        self.assertIn("run_operation", text)
        self.assertIn("ingot_shop.api.demo_shop.v1", text)

    def test_the_next_steps_ask_for_the_package_of_the_parent(self) -> None:
        self.assertIn(
            "A new package `ingot_shop.contrib.transports.grpcio` needs",
            self.steps(SV_DEEP),
        )


class ErrorPolicyFilesTestCase(unittest.TestCase):
    def test_the_policy_goes_into_its_parent(self) -> None:
        with built(EP_REF, EP_USUAL) as out:
            self.assertTrue((out / "ingot_shop/orders/demo_shop.py").is_file())

    def test_the_test_mirrors_the_parent(self) -> None:
        with built(EP_REF, EP_USUAL) as out:
            self.assertTrue((out / "tests/orders/test_demo_shop.py").is_file())

    def test_a_parent_of_one_part_puts_the_test_at_the_root_of_the_tests(self) -> None:
        params = {**EP_USUAL, "parent": "ingot_shop"}
        with built(EP_REF, params) as out:
            self.assertTrue((out / "ingot_shop/demo_shop.py").is_file())
            self.assertTrue((out / "tests/test_demo_shop.py").is_file())

    def test_only_the_policy_and_its_test_are_built(self) -> None:
        with built(EP_REF, EP_USUAL) as out:
            files = sorted(
                str(p.relative_to(out)) for p in out.rglob("*") if p.is_file()
            )
        self.assertEqual(
            files,
            ["ingot_shop/orders/demo_shop.py", "tests/orders/test_demo_shop.py"],
        )


class ErrorPolicyContentTestCase(unittest.TestCase):
    def sources(self, **params: str) -> tuple[str, str]:
        given = {**EP_USUAL, **params}
        name = given["name"].replace("-", "_")
        with built(EP_REF, given) as out:
            policy = next(out.glob(f"ingot_shop/**/{name}.py")).read_text()
            test = next(out.glob(f"tests/**/test_{name}.py")).read_text()
        return policy, test

    def test_the_policy_is_named_after_the_name(self) -> None:
        policy, _ = self.sources()
        self.assertIn("class DemoShopErrorPolicy(BaseStaticGrpcErrorPolicy):", policy)
        self.assertIn('__all__ = ("DemoShopErrorPolicy",)', policy)

    def test_the_policy_takes_the_exception(self) -> None:
        policy, _ = self.sources()
        self.assertIn("from ingot_shop.errors import DemoShopError\n", policy)
        self.assertIn("EXCEPTION = DemoShopError\n", policy)
        self.assertIn("from ingot_grpcio.grpc.errors import", policy)
        self.assertIn("import grpc\n", policy)

    def test_an_exception_of_a_module_of_one_part_is_imported_from_it(self) -> None:
        policy, _ = self.sources(exception="errors.OrderFailed")
        self.assertIn("from errors import OrderFailed\n", policy)

    def test_an_exception_of_a_deep_module_is_imported_from_it(self) -> None:
        policy, _ = self.sources(exception="ingot_shop.errors.orders.deep.Failed")
        self.assertIn("from ingot_shop.errors.orders.deep import Failed\n", policy)
        self.assertIn("EXCEPTION = Failed\n", policy)

    def test_an_exception_named_failed_does_not_clash_with_the_classes(self) -> None:
        policy, test = self.sources(name="failed", exception="ingot_shop.errors.Failed")
        self.assertIn("class FailedErrorPolicy(", policy)
        self.assertIn("EXCEPTION = Failed\n", policy)
        self.assertIn("class FailedRaised(Failed):", test)
        self.assertIn("class FailedErrorPolicyTestCase(", test)

    def test_the_code_is_failed_precondition_when_it_is_not_given(self) -> None:
        policy, test = self.sources()
        self.assertIn("CODE = grpc.StatusCode.FAILED_PRECONDITION\n", policy)
        self.assertIn("grpc.StatusCode.FAILED_PRECONDITION", test)

    def test_the_code_is_the_one_given(self) -> None:
        for code in ("NOT_FOUND", "UNAVAILABLE", "ALREADY_EXISTS"):
            with self.subTest(code=code):
                policy, test = self.sources(code=code)
                self.assertIn(f"CODE = grpc.StatusCode.{code}\n", policy)
                self.assertIn(f"decoded.code, grpc.StatusCode.{code})", test)
                self.assertNotIn("FAILED_PRECONDITION", policy + test)

    def test_the_domain_is_the_one_given(self) -> None:
        policy, test = self.sources()
        self.assertIn('DOMAIN = "shop.example.com"\n', policy)
        self.assertIn('decoded.domain, "shop.example.com")', test)

    def test_the_reason_is_the_exception_class_in_upper_snake(self) -> None:
        cases = (
            ("ingot_shop.errors.DemoShopError", "DEMO_SHOP_ERROR"),
            ("ingot_shop.errors.HTTPTimeoutError", "HTTP_TIMEOUT_ERROR"),
            ("ingot_shop.errors.Failed", "FAILED"),
            ("ingot_shop.errors.OrderV2Error", "ORDER_V2_ERROR"),
        )
        for exception, reason in cases:
            with self.subTest(exception=exception):
                policy, test = self.sources(exception=exception)
                self.assertIn(f'REASON = "{reason}"\n', policy)
                self.assertIn(f'decoded.reason, "{reason}")', test)

    def test_the_reason_is_the_one_given(self) -> None:
        policy, test = self.sources(reason="SHOP_BROKE")
        self.assertIn('REASON = "SHOP_BROKE"\n', policy)
        self.assertIn('decoded.reason, "SHOP_BROKE")', test)
        self.assertNotIn("DEMO_SHOP_ERROR", policy + test)

    def test_the_test_imports_the_policy_and_the_exception(self) -> None:
        _, test = self.sources()
        self.assertIn(
            "from ingot_shop.orders.demo_shop import DemoShopErrorPolicy\n", test
        )
        self.assertIn("from ingot_shop.errors import DemoShopError\n", test)

    def test_the_test_holds_the_policy_in_an_errors_unit_of_a_tiny_project(
        self,
    ) -> None:
        _, test = self.sources()
        self.assertIn("(GrpcErrorsUnit):", test)
        self.assertIn("demo_shop = Slot(DemoShopErrorPolicy)", test)
        self.assertIn("errors = Slot(", test)
        self.assertIn("grpc = Slot(", test)
        self.assertNotIn("ingot_shop.project", test)

    def test_the_test_finds_handles_and_decodes_the_policy(self) -> None:
        _, test = self.sources()
        self.assertIn("server_handler.find_policy(error)", test)
        self.assertIn("server_handler.handle(", test)
        self.assertIn("client_handler.decode(", test)


class ErrorPolicyFormatTestCase(unittest.TestCase):
    def test_the_generated_files_are_valid(self) -> None:
        cases = (
            EP_USUAL,
            {**EP_USUAL, "name": "payment-gateway-adapter", "parent": "a.b.c.d.e"},
            {**EP_USUAL, "exception": "ingot_shop.errors.Failed", "code": "NOT_FOUND"},
        )
        for params in cases:
            with self.subTest(params=params), built(EP_REF, params) as out:
                for path in sorted(out.rglob("*.py")):
                    compile(path.read_text(), str(path), "exec")

    def test_the_generated_files_of_usual_names_are_formatted(self) -> None:
        cases = (
            EP_USUAL,
            {**EP_USUAL, "name": "shop", "parent": "ingot_shop", "code": "NOT_FOUND"},
            {**EP_USUAL, "exception": "ingot_shop.errors.Failed"},
        )
        for params in cases:
            with self.subTest(params=params), built(EP_REF, params) as out:
                for path in sorted(out.rglob("*.py")):
                    text = path.read_text()
                    for number, line in enumerate(text.splitlines(), 1):
                        self.assertLessEqual(len(line), 88, f"{path.name}:{number}")
                    if black is not None:
                        formatted = black.format_str(text, mode=black.Mode())
                        self.assertEqual(text, formatted, path.name)


class ErrorPolicyNextStepsTestCase(unittest.TestCase):
    def steps(self, params: dict[str, str] = EP_USUAL) -> str:
        with tempfile.TemporaryDirectory() as name:
            plan = make_plan(load(EP_REF), Path(name), params)
        self.assertTrue(plan.next_steps)
        return "\n".join(plan.next_steps)

    def test_the_next_steps_are_told_filled_in(self) -> None:
        self.assertNotRegex(self.steps(), r"@[A-Z_]+@")

    def test_the_next_steps_name_the_slot_and_the_policy(self) -> None:
        self.assertIn("demo_shop = Slot(DemoShopErrorPolicy)", self.steps())

    def test_the_next_steps_name_the_exception_the_domain_and_the_reason(self) -> None:
        text = self.steps()
        self.assertIn("DemoShopError", text)
        self.assertIn("shop.example.com/DEMO_SHOP_ERROR", text)

    def test_the_next_steps_name_the_package_of_the_parent(self) -> None:
        self.assertIn("A new package `ingot_shop.orders` needs", self.steps())

    def test_the_class_the_steps_name_is_the_one_built(self) -> None:
        with built(EP_REF, EP_USUAL) as out:
            sources = "".join(p.read_text() for p in out.rglob("*.py"))
        self.assertIn("class DemoShopErrorPolicy", sources)


class ErrorPolicyParamsTestCase(unittest.TestCase):
    def assert_refused(self, **bad: str) -> None:
        with self.assertRaises(InvalidParamError):
            with built(EP_REF, {**EP_USUAL, **bad}):
                pass

    def test_a_missing_param_is_named(self) -> None:
        for key in ("exception", "error_domain", "parent", "name"):
            with self.subTest(key=key):
                params = {k: v for k, v in EP_USUAL.items() if k != key}
                with self.assertRaisesRegex(MissingParamsError, key):
                    with built(EP_REF, params):
                        pass

    def test_a_code_that_is_no_status_code_is_refused(self) -> None:
        for code in ("OK", "ok", "NOT_A_CODE", "not_found", "NOT_FOUND|OK", ""):
            with self.subTest(code=code):
                self.assert_refused(code=code)

    def test_a_reason_that_is_not_upper_snake_is_refused(self) -> None:
        for reason in ("lower", "Mixed_Case", "A__B", "_A", "A_", "1A", "A B", 'A"B'):
            with self.subTest(reason=reason):
                self.assert_refused(reason=reason)

    def test_an_error_domain_that_is_not_a_domain_is_refused(self) -> None:
        for domain in ("Shop.example.com", "shop..com", "shop.com.", 'a"b', "a b", ""):
            with self.subTest(domain=domain):
                self.assert_refused(error_domain=domain)

    def test_an_exception_with_no_module_is_refused(self) -> None:
        self.assert_refused(exception="DemoShopError")

    def test_an_exception_that_is_not_a_class_name_is_refused(self) -> None:
        self.assert_refused(exception="ingot_shop.errors.demo_shop_error")

    def test_an_exception_that_is_nested_in_a_class_is_refused(self) -> None:
        self.assert_refused(exception="ingot_shop.errors.Outer.Inner")


class ProjectFilesTestCase(unittest.TestCase):
    def test_a_package_has_the_files_of_the_project_in_its_parent(self) -> None:
        with built(PJ_REF, PJ_PACKAGE) as out:
            package = out / "shop/demo_shop"
            for name in ("project.py", "settings.py", "logging.py", "grpcio.py"):
                self.assertTrue((package / name).is_file(), name)
            self.assertTrue((out / "tests/demo_shop/test_project.py").is_file())

    def test_a_flat_application_has_its_units_in_extensions(self) -> None:
        with built(PJ_REF, PJ_FLAT) as out:
            self.assertTrue((out / "project.py").is_file())
            for name in ("settings.py", "logging.py", "grpcio.py"):
                self.assertTrue((out / "extensions" / name).is_file(), name)
            self.assertFalse((out / "__init__.py").exists())

    def test_the_files_of_ingots_project_are_there_too(self) -> None:
        with built(PJ_REF, PJ_PACKAGE) as out:
            self.assertTrue((out / "shop/demo_shop/__main__.py").is_file())
            self.assertTrue((out / "shop/demo_shop/__init__.py").is_file())

    def test_the_grpc_files_are_the_ones_of_this_bootstrap_not_the_include(
        self,
    ) -> None:
        with built(PJ_REF, PJ_PACKAGE) as out:
            package = out / "shop/demo_shop"
            for name in ("project.py", "settings.py", "logging.py"):
                self.assertIn("ingot_grpcio", (package / name).read_text(), name)
            self.assertNotIn("ingot_grpcio", (package / "__main__.py").read_text())


class ProjectContentTestCase(unittest.TestCase):
    def source(self, params: dict[str, str], path: str) -> str:
        with built(PJ_REF, params) as out:
            return (out / path).read_text()

    def test_the_project_is_the_grpc_project_of_the_name(self) -> None:
        cases = (
            (PJ_PACKAGE, "shop/demo_shop/project.py", "DemoShop"),
            (PJ_FLAT, "project.py", "App"),
            (PJ_LONG, "ingot_shop/contrib/payment_gateway_adapter/project.py", None),
        )
        for params, path, prefix in cases:
            with self.subTest(params=params):
                text = self.source(params, path)
                self.assertIn("from ingot_grpcio import GrpcProject", text)
                if prefix is not None:
                    self.assertIn(f"class {prefix}Project(GrpcProject):", text)
                else:
                    self.assertIn("class PaymentGatewayAdapterProject(", text)

    def test_the_project_has_the_slots_of_its_three_units(self) -> None:
        text = self.source(PJ_PACKAGE, "shop/demo_shop/project.py")
        self.assertIn("settings = Slot(DemoShopSettingsUnit)", text)
        self.assertIn("logging = Slot(DemoShopLoggingUnit)", text)
        self.assertIn("grpc = Slot(DemoShopGrpcUnit)", text)

    def test_a_package_imports_its_units_relatively(self) -> None:
        text = self.source(PJ_PACKAGE, "shop/demo_shop/project.py")
        self.assertIn("from .grpcio import DemoShopGrpcUnit", text)
        self.assertIn("from .settings import DemoShopSettingsUnit", text)

    def test_the_env_prefix_is_set_in_a_flat_application_only(self) -> None:
        flat = self.source(PJ_FLAT, "project.py")
        self.assertIn('env_configs_prefix = "APP"', flat)
        package = self.source(PJ_PACKAGE, "shop/demo_shop/project.py")
        self.assertNotIn("env_configs_prefix =", package)

    def test_the_configs_extend_the_grpc_configs(self) -> None:
        text = self.source(PJ_PACKAGE, "shop/demo_shop/settings.py")
        self.assertIn("class DemoShopConfigs(GrpcConfigs):", text)
        self.assertIn("from ingot_grpcio.settings.configs import GrpcConfigs", text)
        self.assertIn("configs = Slot(DemoShopConfigs)", text)

    def test_the_settings_unit_extends_the_grpc_settings_unit(self) -> None:
        text = self.source(PJ_PACKAGE, "shop/demo_shop/settings.py")
        self.assertIn("class DemoShopSettingsUnit(GrpcSettingsUnit):", text)
        self.assertIn("from ingot_grpcio.settings import GrpcSettingsUnit", text)

    def test_the_logging_unit_extends_the_grpc_logging_unit(self) -> None:
        text = self.source(PJ_PACKAGE, "shop/demo_shop/logging.py")
        self.assertIn("class DemoShopLoggingUnit(GrpcLoggingUnit):", text)
        self.assertIn("from ingot_grpcio.logging import GrpcLoggingUnit", text)
        self.assertIn("@t.override", text)

    def test_the_server_is_the_default_one_in_the_slot_default(self) -> None:
        text = self.source(PJ_PACKAGE, "shop/demo_shop/grpcio.py")
        self.assertIn("class DemoShopGrpcServer(DefaultGrpcServer):", text)
        self.assertIn("default = Slot(DemoShopGrpcServer)", text)

    def test_the_grpc_unit_holds_the_servers_and_the_errors(self) -> None:
        text = self.source(PJ_PACKAGE, "shop/demo_shop/grpcio.py")
        self.assertIn("class DemoShopGrpcUnit(GrpcUnit):", text)
        self.assertIn("servers = Slot(DemoShopGrpcServersUnit)", text)
        self.assertIn("errors = Slot(DemoShopGrpcErrorsUnit)", text)
        self.assertIn("class DemoShopGrpcServersUnit(GrpcServersUnit):", text)
        self.assertIn("class DemoShopGrpcErrorsUnit(GrpcErrorsUnit):", text)

    def test_the_flat_application_names_its_classes_after_app(self) -> None:
        text = self.source(PJ_FLAT, "extensions/grpcio.py")
        self.assertIn("class AppGrpcServer(DefaultGrpcServer):", text)
        self.assertIn("class AppGrpcUnit(GrpcUnit):", text)

    def test_the_test_is_the_one_of_the_project(self) -> None:
        text = self.source(PJ_PACKAGE, "tests/demo_shop/test_project.py")
        self.assertIn("from shop.demo_shop import DemoShopProject", text)

    def test_the_classes_of_a_long_name_are_all_made(self) -> None:
        text = self.source(
            PJ_LONG, "ingot_shop/contrib/payment_gateway_adapter/grpcio.py"
        )
        self.assertIn("class PaymentGatewayAdapterGrpcServer(DefaultGrpcServer):", text)


class ProjectNextStepsTestCase(unittest.TestCase):
    def steps(self, params: dict[str, str]) -> str:
        with tempfile.TemporaryDirectory() as name:
            plan = make_plan(load(PJ_REF), Path(name), params)
        self.assertTrue(plan.next_steps)
        return "\n".join(plan.next_steps)

    def test_the_next_steps_are_told_filled_in(self) -> None:
        for params in (PJ_PACKAGE, PJ_FLAT, PJ_ONE, PJ_LONG):
            with self.subTest(params=params):
                self.assertNotRegex(self.steps(params), r"@[A-Z_]+@")

    def test_the_next_steps_name_the_server_component_and_its_config(self) -> None:
        text = self.steps(PJ_PACKAGE)
        self.assertIn("grpc.servers.default", text)
        self.assertIn("GRPC_DEFAULT_PORT", text)
        self.assertIn("ingot-grpcio/servicer", text)

    def test_the_steps_of_this_bootstrap_come_before_the_ones_of_the_include(
        self,
    ) -> None:
        text = self.steps(PJ_PACKAGE)
        ours = text.index("grpc.servers.default")
        theirs = text.index("python -m shop.demo_shop")
        self.assertLess(ours, theirs)

    def test_the_command_to_run_is_the_one_of_the_name(self) -> None:
        cases = (
            (PJ_PACKAGE, "python -m shop.demo_shop"),
            (PJ_FLAT, "python ."),
            (PJ_ONE, "python -m shop"),
        )
        for params, command in cases:
            with self.subTest(params=params):
                self.assertIn(command, self.steps(params))


class ProjectParamsTestCase(unittest.TestCase):
    def test_only_the_name_and_the_parent_are_params(self) -> None:
        for key in ("rpc", "contract", "unit", "project"):
            with self.subTest(key=key):
                with self.assertRaises(UnknownParamError):
                    with built(PJ_REF, {**PJ_PACKAGE, key: "x"}):
                        pass

    def test_no_param_is_required(self) -> None:
        with built(PJ_REF, PJ_FLAT):
            pass

    def test_a_name_that_is_not_kebab_or_snake_case_is_refused(self) -> None:
        for name in ("Demo", "demo shop", "1demo", "demo--shop", "-demo"):
            with self.subTest(name=name):
                with self.assertRaises(InvalidParamError):
                    with built(PJ_REF, {"name": name}):
                        pass

    def test_a_name_that_cannot_be_a_package_is_refused(self) -> None:
        for name in ("for", "ingots"):
            with self.subTest(name=name):
                with self.assertRaises(BootstrapError):
                    with built(PJ_REF, {"name": name}):
                        pass

    def test_a_parent_needs_a_name(self) -> None:
        with self.assertRaisesRegex(BootstrapError, "needs a `name`"):
            with built(PJ_REF, {"parent": "shop"}):
                pass


class ProjectFormatTestCase(unittest.TestCase):
    def test_the_generated_files_are_valid(self) -> None:
        for params in (PJ_FLAT, PJ_ONE, PJ_PACKAGE, PJ_LONG):
            with self.subTest(params=params), built(PJ_REF, params) as out:
                for path in sorted(out.rglob("*.py")):
                    compile(path.read_text(), str(path), "exec")

    def test_the_generated_files_of_usual_names_are_formatted(self) -> None:
        for params in (PJ_FLAT, PJ_ONE, PJ_PACKAGE):
            with self.subTest(params=params), built(PJ_REF, params) as out:
                for path in sorted(out.rglob("*.py")):
                    text = path.read_text()
                    for number, line in enumerate(text.splitlines(), 1):
                        self.assertLessEqual(len(line), 88, f"{path.name}:{number}")
                    if black is not None:
                        formatted = black.format_str(text, mode=black.Mode())
                        self.assertEqual(text, formatted, path.name)
