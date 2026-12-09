from backend.step3_ledger import DATA, on_approve


def main() -> None:
    db = DATA / "test.db"
    db.unlink(missing_ok=True)

    print(on_approve("ragi", "P001", "demo_region", 2, db=db))
    print(on_approve("ragi", "P001", "demo_region", 2, db=db))
    print(on_approve("ragi", "P002", "demo_region", 100, db=db))


if __name__ == "__main__":
    main()