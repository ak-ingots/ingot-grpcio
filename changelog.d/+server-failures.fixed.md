An RPC awaiting a task that was cancelled is answered `INTERNAL`: the client waited
for its deadline. A server that fails to start frees its port.
