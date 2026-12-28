import sys

from .invoice import render_invoice
from .loader import load_catalog, load_orders
from .order import price_order


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python -m shop.cli ORDERS.json", file=sys.stderr)
        return 2
    catalog = load_catalog()
    print("\n\n".join(render_invoice(price_order(o, catalog)) for o in load_orders(argv[0])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
