"""app.py reaches the stats model through _model(); a bare `model.X` or
getattr(model, ...) is a NameError at runtime. It broke Settings -> Model
weights and Check a prop on Dec 17 2026."""
import ast
import os


def test_app_never_uses_a_bare_model_module_name():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")).read()
    tree = ast.parse(src)
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "model":
            bad.append(node.lineno)
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "getattr" and node.args \
                and isinstance(node.args[0], ast.Name) and node.args[0].id == "model":
            bad.append(node.lineno)
    assert not bad, bad


if __name__ == "__main__":
    test_app_never_uses_a_bare_model_module_name()
    print("ok")
