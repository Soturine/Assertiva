# One shipping rule in several stacks

Orders of 100.00 or more ship for free, the others pay 9.90, and a negative total is refused. Every stack has the same kinds of
test: some that hold, one whose expectation is wrong on purpose (`old fee`), one that waits, and one trap that its own tool
reports as a success or hides. `GROUND_TRUTH.json` was written before any adapter ran on them. `dotnet-platform` holds xUnit v3 and MSTest under
Microsoft.Testing.Platform, which `dotnet test` runs another way.
