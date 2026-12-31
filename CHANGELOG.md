# ingot-grpcio Changelog

ingot-grpcio is rewritten from scratch starting with 0.9.0; versions up
to 0.8.0 on TestPyPI are the previous implementation.

<!-- towncrier release notes start -->

## [0.24.0] - 2026-12-31
### Added
- The extra `otel`: `ingot_grpcio.contrib.otel` tells the duration of the calls of
  a server, by their method and code, to OpenTelemetry by ingot-otel.

## [0.23.0] - 2026-12-31
### Changed
- An operation refused to its caller, `OperationPermissionsError`, is answered by `PERMISSION_DENIED`, no more `INTERNAL`. A policy of an application for this exception goes to the slot `permissions` of its errors unit: in another slot the class is refused.
- Moved on to ingots 0.43.

## [0.22.0] - 2026-12-26
### Changed
- Moved on to ingots 0.42.

### Fixed
- An RPC awaiting a task that was cancelled is answered `INTERNAL`: the client waited
  for its deadline. A server that fails to start frees its port.
- `write()` of a call streaming its requests to a unary response hung. A failed call
  of a unary response tells its `code()`, `details()` and metadata, which raised
  `GrpcError`. The failure of an interceptor after that of the errors, and one
  whose status cannot be read, are a `GrpcError` too.

### Security
- A client no longer gets the text of an exception raised by an interceptor of the
  server or by a policy that fails: the first is answered by its policy, the second
  is `INTERNAL`, logged on the server, as a policy giving a code of no failure.

## [0.21.0] - 2026-12-25
### Added
- Added the bootstrap `ingot-grpcio/contract`, the proto file of a service with its first RPC and a test that compiles it.
- Added the bootstrap `ingot-grpcio/error-policy`, the policy of an exception with its status code, `ErrorInfo` domain and reason, and a test running it through the errors unit.
- Added the bootstrap `ingot-grpcio/project`, a project that serves gRPC: its settings, logging and gRPC units, the project, an entry point and a test, flat or as a package.
- Added the bootstrap `ingot-grpcio/servicer`, the servicer of a service running the operation of its RPC, with its binding and a test serving it on a free port.

### Changed
- On ingots 0.41.

## [0.20.0] - 2026-12-24
### Changed
- On ingots 0.40.

## [0.19.0] - 2026-12-05
### Changed
- On ingots 0.39: a servicer runs an operation for `ANONYMOUS` of the
  operations by default, a caller with no permissions, in place of the
  anonymous caller of `operations.callers`; the demo opens its echo by
  operations requiring nothing.

## [0.18.0] - 2026-11-27
### Changed
- The commands in `ingot_grpcio.cli`, the domain of the commands, its modules
  as the tree goes: `GrpcCliUnit` imported from `ingot_grpcio.cli`,
  `GrpcCommandsUnit` and `grpc export` from `ingot_grpcio.cli.grpc`; the
  module `ingot_grpcio.grpc.commands` is gone.

## [0.17.0] - 2026-11-27
### Changed
- On ingots 0.38: the command line a domain of the defaults. `grpc export` is
  a command of `GrpcCommandsUnit`, under `GrpcCliUnit`, the unit `cli` of
  `GrpcProject`; `GrpcUnit` is a plain unit. An application with commands of
  its own extends `GrpcCliUnit`, and joins it with the units `cli` of its
  other addons.

## [0.16.0] - 2026-11-24
### Changed
- Moved on to ingots 0.37.
- `examples/echo` is `examples/demo`, laid out as an application is: at its
  root `project.py`, collecting `extensions/`, a module each for what it
  extends, the settings, the logging, the operations and gRPC, beside the
  domain `echo/` and its contract, run as `python .` from it.

## [0.15.0] - 2026-11-20
### Changed
- Moved on to ingots 0.36.

## [0.14.0] - 2026-11-17
### Changed
- Moved on to ingots 0.35.

## [0.13.0] - 2026-11-14
### Changed
- Moved on to ingots 0.34. A servicer is an entity under the unit of its
  server, named by the server and the service, `build_servicer(parent,
  name)` of a service in place of `build_servicer(project)`.

## [0.12.1] - 2026-11-13
### Added
- A servicer runs an operation of the project for the caller of a call,
  `GrpcServicer.run_operation(factory, parameters, context)`: the caller is
  of its hook `_get_caller(context)`, the anonymous one of the project in
  `GrpcServicer`, `operations.callers.get_anonymous()`, with what the
  application gives anyone, which an application or an addon overrides with
  how a call tells its caller.

### Changed
- Requires ingots 0.33.2 (`>=0.33.2,<0.34`), for the callers of its operations.

## [0.12.0] - 2026-11-10
### Changed
- Moved on to ingots 0.33. The units of the addon that group others are named
  by their kind, as ADR 0014 of the ecosystem says: `GrpcSettings` is
  `GrpcSettingsUnit`, `GrpcLogging` `GrpcLoggingUnit`, `GrpcClients`
  `GrpcClientsUnit`, `GrpcServers` `GrpcServersUnit` and `GrpcErrors`
  `GrpcErrorsUnit`; the servers, the clients, the servicers and the policies
  keep their names, of their role.

## [0.11.0] - 2026-11-01
### Changed
- Moved on to ingots 0.32.

## [0.10.0] - 2026-10-25
### Added
- Added gRPC servers: `GrpcProject.grpc`, with `grpc.servers`, whose `default` is a component configured by `GRPC_DEFAULT_LISTEN_HOST`, `GRPC_DEFAULT_PORT`, `GRPC_DEFAULT_MAX_CONCURRENT_RPCS` and `GRPC_DEFAULT_SHUTDOWN_GRACE`. A binding, a plain class, declares the services of a server as attributes, `echo = GrpcService(demo_pb2_grpc.EchoStub, Echo)`: the service finds the code grpcio generates from the stub, and its optional servicer, a `GrpcServicer`, implements it. A server extends its bindings (`class AppGrpcServer(AppGrpcBinding, DefaultGrpcServer)`) and serves their services, `server.echo` being its servicer; `BaseGrpcServer` is the base of other servers.
- Added the clients: `grpc.clients.default`, a component, calls the default server at `GRPC_DEFAULT_HOST` (`localhost`) on `GRPC_DEFAULT_PORT`. A client extends the bindings of its server, as the server does, and `client.echo` is the stub of a service on its channel, typed as the async stub of mypy-protobuf; a contract alone, `GrpcService(EchoStub)`, is enough for a client. A failed call raises a `GrpcError`, decoded by `grpc.errors.client_handler`, with the `AioRpcError` as its cause; the call stays a call of grpcio. Another client extends `BaseGrpcClient`; its interceptors come from `_iter_interceptors()`, and one of several kinds of RPCs is split into a part for each, which grpcio itself does not do.
- Added the errors of the calls: a policy in `grpc.errors` (`BaseGrpcErrorPolicy`, or `BaseStaticGrpcErrorPolicy` with its status in constants) encodes an exception of the business logic into the status of the call, with an `ErrorInfo` of its domain, reason and metadata and the details it gives; a server logs the exception at the `LOG_LEVEL` of its policy, `logging.INFO` by default, with the traceback when the policy has `LOG_EXC_INFO`. Every other exception reaches the client as `INTERNAL`, "internal error", with a `DebugInfo` of its traceback only when `GRPC_DEFAULT_IS_SEND_DEBUG_INFO` is on. A server takes its interceptors from the hook `_iter_interceptors()`, the outermost first; the default server yields `ServerGrpcErrorsInterceptor`, which encodes them with `grpc.errors.server_handler`.
- Added the export of the services for client SDKs: `grpc export --output PATH` writes the services of the servers of `grpc.servers`, or of those given by `--server NAME` (repeated for more), to a `FileDescriptorSet` complete with the files they import, from which `protoc --descriptor_set_in` or buf generate SDKs. A file keeps only the services the servers serve. `build_descriptor_set()` builds the set of any services.
- Added the reflection of a server, for visual clients such as grpcurl, grpcui or Postman: `GRPC_DEFAULT_IS_REFLECTION` (off by default) turns it on, with the extra `reflection`, and the server describes exactly the services it serves, as `grpc export` writes them. A server is created in the new hook `_create_server()` and prepared, its services added, its port bound and its reflection added, in `_prepare_server()`, where a subclass adds more.

### Changed
- Moved on to ingots 0.31 (`>=0.31.0,<0.32`).
- The addon is laid out as `ingots.defaults`, and its classes take the prefix `Grpc`: `GrpcProject` from `ingot_grpcio`, `GrpcSettings` from `ingot_grpcio.settings`, `GrpcConfigs` from `ingot_grpcio.settings.configs` and `GrpcLogging` from `ingot_grpcio.logging`, instead of `Project`, `Settings`, `Configs` and `Logging` from `ingot_grpcio`.

## [0.9.0] - 2026-10-23
### Added
- Started ingot-grpcio, an addon of Ingots for grpcio, for `ingots` 0.30.1 and later 0.30 releases. Its skeleton: `Project`, the project of the defaults with the addon's `Settings`, whose `Configs` add `GRPC_LOGGING_LEVEL`, and `Logging`, which adds the logger `ingot_grpcio` at that level; `python -m ingot_grpcio` runs it on its own. The development automation of the ecosystem comes with it: `make check` (lint, tests on the working tree and on the built wheel for every supported Python, coverage, changelog check), towncrier news fragments, and the `ci` and `release` workflows.
