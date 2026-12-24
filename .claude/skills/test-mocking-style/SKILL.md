---
name: test-mocking-style
description: Use when writing or reviewing test doubles/mocks anywhere in this workspace, to keep injection seams, Protocol vs Callable choices, and create_autospec usage consistent with established conventions.
---

**Injection seam: a field of the agent, or a required argument.** An agent is a
frozen, keyword-only dataclass its process's root builds once, with every port a
field, and what is known of the incident comes with each call of its named method:
`Investigator(fetch_logs=..., publisher=..., ...).investigate(alert, incident_id,
leads=..., ...)`. A test builds the same object with doubles in its fields.
Anything smaller stays a function that takes its collaborators as required
arguments (`def some_node(state, collaborator: Collaborator) -> ...`), a LangGraph
node included: LangGraph only ever needs a plain `state -> dict` callable, and a
class-based node was tried in this codebase and reverted.

**A dependency defaults only to the real thing.** `sleep=time.sleep` is fine; a
publisher nobody hears is not, because whoever forgets it is told nothing.
Required, a forgotten one is a type error where the agent is built - but not
inside a `partial`, whose missing arguments mypy does not report.

**`unittest.mock` (`create_autospec`, `Mock(spec=...)`) is a fine test double.
`unittest.mock.patch` is not.** Two independent reasons, not just style:
- `patch()` targets a module-level import instead of the injection seam itself -
  fragile ("patch where it's used, not where it's defined").
- It doesn't even work correctly against a default argument: default values
  are captured once, when the `def` statement runs - patching the underlying name
  afterward has zero effect on what the default already resolved to. Verified
  directly: patching a module attribute after a function using it as a default
  arg is defined does not change what that function calls.

**A port is always a `Protocol`, never a `Callable[[...], ...]` alias.** Its name
is the role, and it is what every adapter, double and root is written against, so
it is the same kind of thing whichever port a reader opens. Where the port asks
one question and its adapter is a function whose settings are bound at the root,
that is `__call__`, with its arguments positional-only: a function, a `partial`
and a lambda are then each an adapter as they stand. Where it asks several
questions, or its adapter is an object, each question is a named method.

**Any other collaborator is a `Callable` alias, and a `Protocol` when either:**
1. it is called with keyword arguments (a `Callable[...]` alias can only express
   positional parameter types), or
2. a test needs `create_autospec` to target it directly (a `Callable[...]` alias
   isn't introspectable at runtime - `create_autospec` needs a real class or
   function to inspect; a `Protocol`'s `__call__` method gives it one).

**Two `create_autospec` gotchas, both confirmed empirically in this workspace -
don't assume the obvious API works:**
- `create_autospec(some_function)` on a plain function returns a real function
  object with mock-tracking attributes bolted on (`.return_value`, `.call_args`,
  etc.) - not a `MagicMock` instance. It has no `.configure_mock`. Set
  `.return_value = ...` directly instead.
- `create_autospec(SomeProtocol, instance=True)` does not strip `self` from the
  Protocol's `__call__` signature when building its internal spec signature. This
  makes `.assert_called_with(...)`/`.assert_called_once_with(...)` fail even when
  the actual and expected calls print identically in the error message. Work
  around it by comparing `mock.call_args == call(*args, **kwargs)` directly
  instead of using the `assert_called_*_with` methods.

**Don't mock/autospec a private (`_`-prefixed) name.** Spec against the public
contract - the real public function, or a public `Protocol`/class - not an
internal default-implementation detail. If the thing worth specing against is
private, that's a sign it needs a public type (usually a `Protocol`) instead.
