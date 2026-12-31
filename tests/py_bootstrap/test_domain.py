"""The bootstraps of the domain: what they build is formatted and runs."""

import shutil
import subprocess
import sys
import unittest
from importlib.util import find_spec
from pathlib import Path

from py_bootstrap.discovery import load
from py_bootstrap.errors import InvalidParamError
from py_bootstrap.plan import make_plan
from py_bootstrap.testing import BootstrapContractMixin, built

black = __import__("black") if find_spec("black") else None

CONTRACT = "ingot-grpcio/contract"
SERVICER = "ingot-grpcio/servicer"
ERROR_POLICY = "ingot-grpcio/error-policy"
PROJECT = "ingot-grpcio/project"

ORDER = {"name": "order", "parent": "ingot_shop.api", "rpc": "get-order"}
ORDER_SERVICER = {
    "name": "order",
    "parent": "ingot_shop.grpc",
    "contract": "ingot_shop.api.order.v1",
    "rpc": "get-order",
    "project": "ingot_shop.project.ShopProject",
    "unit": "orders",
}
# names of several words, the packages at the root of the application
GATEWAY = {"name": "pay-gateway", "parent": "ingot_shop", "rpc": "list_all_new_orders"}
GATEWAY_SERVICER = {
    "name": "pay-gateway",
    "parent": "ingot_shop.contrib.transports.grpcio",
    "contract": "ingot_shop.pay_gateway.v1",
    "rpc": "list_all_new_orders",
    "project": "ingot_shop.contrib.shop.project.PayProject",
    "unit": "pay_orders",
}
CLOSED = {
    "name": "shop-closed",
    "parent": "ingot_shop.orders",
    "exception": "ingot_shop.errors.ShopClosedError",
    "error_domain": "shop.example.com",
}
FLAT: dict[str, str] = {}
PACKAGE = {"name": "demo-shop", "parent": "shop"}


class DomainTestCase(BootstrapContractMixin, unittest.TestCase):
    DOMAIN = "ingot-grpcio"
    PARAMS = {
        CONTRACT: ORDER,
        SERVICER: ORDER_SERVICER,
        ERROR_POLICY: CLOSED,
        PROJECT: PACKAGE,
    }

    def test_the_files_built_are_formatted(self) -> None:
        for reference, params in (
            (CONTRACT, ORDER),
            (CONTRACT, GATEWAY),
            (SERVICER, ORDER_SERVICER),
            (ERROR_POLICY, CLOSED),
            (PROJECT, FLAT),
            (PROJECT, PACKAGE),
        ):
            with self.subTest(reference, params=params):
                with built(reference, params) as out:
                    for path in sorted(out.rglob("*.py")):
                        text = path.read_text()
                        for number, line in enumerate(text.splitlines(), 1):
                            self.assertLessEqual(len(line), 88, f"{path.name}:{number}")
                        if black is not None:
                            formatted = black.format_str(text, mode=black.Mode())
                            self.assertEqual(text, formatted, path.name)

    def test_a_value_that_would_not_run_is_refused(self) -> None:
        for reference, params, key, values in (
            (CONTRACT, ORDER, "rpc", ("GetOrder", "get--order", "-get", "get order")),
            (SERVICER, ORDER_SERVICER, "rpc", ("GetOrder",)),
            # a package `grpc` at the root would hide grpcio
            (SERVICER, ORDER_SERVICER, "parent", ("grpc", "grpc.api", "ingot-shop")),
            (SERVICER, ORDER_SERVICER, "contract", ("ingot_shop..v1", "ingot-shop.v1")),
            (SERVICER, ORDER_SERVICER, "project", ("ShopProject", "shop.shopProject")),
            (SERVICER, ORDER_SERVICER, "unit", ("Orders", "orders.sub")),
            (ERROR_POLICY, CLOSED, "code", ("OK", "NOT_A_CODE", "not_found", "")),
            (ERROR_POLICY, CLOSED, "reason", ("lower", "A__B", "A_", "1A", 'A"B')),
            (ERROR_POLICY, CLOSED, "error_domain", ("Shop.com", "shop..com", 'a"b')),
            (
                ERROR_POLICY,
                CLOSED,
                "exception",
                ("ShopError", "errors.shop_error", "errors.Outer.Inner"),
            ),
        ):
            for value in values:
                with self.subTest(reference, key=key, value=value):
                    with self.assertRaisesRegex(InvalidParamError, key):
                        make_plan(
                            load(reference), Path("nowhere"), {**params, key: value}
                        )

    def test_the_next_steps_tell_what_is_left(self) -> None:
        for reference, params, told in (
            (
                CONTRACT,
                ORDER,
                ("make proto", "`ingot_shop/api/order/v1/order.proto`", SERVICER),
            ),
            (
                SERVICER,
                ORDER_SERVICER,
                (
                    "op_get_order = Factory(",
                    "the unit `orders`",
                    "class AppGrpcServer(OrderGrpcBinding, DefaultGrpcServer)",
                    "_get_caller",
                    "make proto",
                ),
            ),
            (
                ERROR_POLICY,
                CLOSED,
                (
                    "shop_closed = Slot(ShopClosedErrorPolicy)",
                    "shop.example.com/SHOP_CLOSED_ERROR",
                ),
            ),
            (
                PROJECT,
                PACKAGE,
                (
                    "grpc.servers.default",
                    "GRPC_DEFAULT_PORT",
                    SERVICER,
                    "python -m shop.demo_shop",
                ),
            ),
        ):
            with self.subTest(reference):
                steps = make_plan(load(reference), Path("nowhere"), params).next_steps
                text = "\n".join(steps)
                self.assertNotRegex(text, r"@[A-Z_]+@")
                for part in told:
                    self.assertIn(part, text)


class RunTestCase(unittest.TestCase):
    """What is built runs, its tests first."""

    def run_python(self, root: Path, *argv: str) -> str:
        done = subprocess.run(
            [sys.executable, "-m", *argv],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout + done.stderr

    def run_tests(self, root: Path, count: int) -> None:
        for path in list(root.rglob("*.py")):  # as the next steps ask for
            for folder in path.relative_to(root).parents[:-1]:
                (root / folder / "__init__.py").touch()
        out = self.run_python(root, "unittest", "discover", "-s", "tests", "-t", ".")
        self.assertRegex(out, rf"Ran {count} tests?\b")
        self.assertNotIn("skipped", out)

    def show(self, root: Path, *lines: str) -> list[str]:
        (root / "show.py").write_text("\n".join(lines))
        return self.run_python(root, "show").splitlines()

    @unittest.skipUnless(find_spec("grpc_tools"), "no grpcio-tools")
    def test_a_servicer_serves_the_contract_built_before_it(self) -> None:
        cases: tuple[tuple[dict[str, str], dict[str, str], str, list[str]], ...] = (
            (
                ORDER,
                ORDER_SERVICER,
                "from ingot_shop.grpc.order import OrderGrpcBinding as Binding",
                [
                    "order ingot_shop.api.order.v1.Order OrderServicer",
                    "GetOrder GetOrderRequest GetOrderResponse",
                ],
            ),
            (
                GATEWAY,
                GATEWAY_SERVICER,
                "from ingot_shop.contrib.transports.grpcio.pay_gateway "
                "import PayGatewayGrpcBinding as Binding",
                [
                    "pay_gateway ingot_shop.pay_gateway.v1.PayGateway "
                    "PayGatewayServicer",
                    "ListAllNewOrders ListAllNewOrdersRequest ListAllNewOrdersResponse",
                ],
            ),
        )
        for contract, servicer, binding, shown in cases:
            with (
                self.subTest(contract["name"]),
                built(CONTRACT, contract) as out,
                built(SERVICER, servicer) as over,
            ):
                shutil.copytree(over, out, dirs_exist_ok=True)
                [proto] = out.rglob("*.proto")
                self.run_python(
                    out,
                    "grpc_tools.protoc",
                    "-I.",
                    "--python_out=.",
                    "--grpc_python_out=.",
                    str(proto.relative_to(out)),
                )
                # the contract compiles, the servicer runs its operation
                self.run_tests(out, 2)
                lines = self.show(
                    out,
                    binding,
                    "from ingot_grpcio.grpc.services import GrpcService",
                    "[service] = [",
                    "    value for value in vars(Binding).values()",
                    "    if isinstance(value, GrpcService)",
                    "]",
                    "print(service.name, service.full_name,",
                    "      service.servicer_cls.__name__)",
                    "for method in service.descriptor.methods:",
                    "    print(method.name, method.input_type.name,",
                    "          method.output_type.name)",
                )
                self.assertEqual(lines, shown)

    def test_an_error_policy_answers_its_exception(self) -> None:
        for exception, given, shown in (
            ("ShopClosedError", {}, "FAILED_PRECONDITION SHOP_CLOSED_ERROR"),
            ("HTTPTimeoutError", {"code": "NOT_FOUND"}, "NOT_FOUND HTTP_TIMEOUT_ERROR"),
            ("OrderV2Error", {}, "FAILED_PRECONDITION ORDER_V2_ERROR"),
            ("Failed", {"reason": "SHOP_BROKE"}, "FAILED_PRECONDITION SHOP_BROKE"),
        ):
            params = {**CLOSED, "exception": f"ingot_shop.errors.{exception}", **given}
            with self.subTest(exception), built(ERROR_POLICY, params) as out:
                (out / "ingot_shop/errors.py").write_text(
                    f"class {exception}(Exception):\n    pass\n"
                )
                self.run_tests(out, 1)
                lines = self.show(
                    out,
                    "from ingot_shop.orders.shop_closed import ShopClosedErrorPolicy",
                    "policy = ShopClosedErrorPolicy",
                    "print(policy.CODE.name, policy.REASON)",
                    "print(policy.DOMAIN, policy.EXCEPTION.__name__)",
                )
                self.assertEqual(lines, [shown, f"shop.example.com {exception}"])

    def test_a_project_runs_with_its_own_units(self) -> None:
        for params, module, name, prefix in (
            (FLAT, "project", "App", "APP"),
            (PACKAGE, "shop.demo_shop.project", "DemoShop", "INGOT"),
        ):
            with self.subTest(module), built(PROJECT, params) as out:
                self.run_tests(out, 3)
                lines = self.show(
                    out,
                    "from ingot_grpcio import GrpcProject",
                    "from ingot_grpcio.settings.configs import GrpcConfigs",
                    f"from {module} import {name}Project as Project",
                    "project = Project()",
                    "print(isinstance(project, GrpcProject))",
                    "print(isinstance(project.settings.configs, GrpcConfigs))",
                    "print('ingot_grpcio' in project.logging.build_loggers())",
                    "print(project.env_configs_prefix)",
                    "print(type(project.grpc.servers.default).__name__)",
                    "print(type(project.grpc.errors).__name__)",
                )
                self.assertEqual(
                    lines,
                    ["True"] * 3
                    + [prefix, f"{name}GrpcServer", f"{name}GrpcErrorsUnit"],
                )
