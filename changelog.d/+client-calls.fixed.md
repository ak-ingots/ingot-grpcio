`write()` of a call streaming its requests to a unary response hung. A failed call
of a unary response tells its `code()`, `details()` and metadata, which raised
`GrpcError`. The failure of an interceptor after that of the errors, and one
whose status cannot be read, are a `GrpcError` too.
