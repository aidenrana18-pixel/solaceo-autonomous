"""The applications, their databases and the sheets' made-up records. Only the evaluator uses this."""
from __future__ import annotations

import json
import random
import subprocess
from pathlib import Path

SECRETS = Path("/root/eval")
APPS = {
    "snipeit": {
        "container": "snipeit", "port": 8802, "db": "snipeit", "table": "suppliers", "kind": "suppliers", "file": "suppliers.xlsx",
        "columns": {"Company": "name", "Street": "address", "Town": "city", "Postcode": "zip", "Country": "country",
                    "Contact person": "contact", "Telephone": "phone", "E-mail": "email"},
        "logs": {"action_logs", "users", "login_attempts", "migrations", "sessions", "cache"},
        "own": {"id", "created_at", "updated_at", "created_by"},
    },
    "dolibarr": {
        "container": "dolibarr", "port": 8801, "db": "dolibarr", "table": "llx_socpeople", "key": "rowid", "kind": "contacts", "file": "contacts.xlsx",
        "columns": {"Surname": "lastname", "Given name": "firstname", "Role": "poste", "Street": "address", "Postcode": "zip", "Town": "town",
                    "Country": "fk_pays", "Office phone": "phone", "Mobile": "phone_mobile", "E-mail": "email"},
        "logs": {"llx_actioncomm", "llx_actioncomm_resources", "llx_user", "llx_events", "llx_session", "llx_blockedlog", "llx_const", "llx_user_param"},
        "own": {"rowid", "datec", "tms", "fk_user_creat", "fk_user_modif"},
    },
    "glpi": {
        "container": "glpi", "port": 8803, "db": "glpi", "table": "glpi_contacts", "kind": "contacts", "file": "contacts.xlsx",
        # GLPI has no free text for a role, so the sheet for it has none
        "columns": {"Surname": "name", "Given name": "firstname", "Street": "address", "Postcode": "postcode", "Town": "town",
                    "Country": "country", "Office phone": "phone", "Mobile": "mobile", "E-mail": "email"},
        "logs": {"glpi_logs", "glpi_events", "glpi_crontasks", "glpi_crontasklogs", "glpi_users", "glpi_configs"},
        "own": {"id", "date_mod", "date_creation"},
    },
    "kimai": {
        "container": "kimai", "inside": ":8001", "port": 8804, "db": "kimai", "table": "kimai2_customers", "kind": "customers", "file": "customers.xlsx",
        "columns": {"Name": "name", "Street": "address_line1", "Town": "city", "Postcode": "postcode", "Country": "country",
                    "Contact person": "contact", "Telephone": "phone", "E-mail": "email"},
        "logs": {"kimai2_users", "kimai2_user_preferences", "kimai2_sessions"},
        "own": {"id", "created_at", "number", "currency", "timezone"},  # the last three are filled in by the application itself
    },
    "mautic": {
        "container": "mautic", "port": 8805, "db": "mautic", "table": "leads", "kind": "contacts", "file": "contacts.xlsx",
        "columns": {"Surname": "lastname", "Given name": "firstname", "Role": "position", "Street": "address1", "Postcode": "zipcode", "Town": "city",
                    "Country": "country", "Office phone": "phone", "Mobile": "mobile", "E-mail": "email"},
        "logs": {"audit_log", "users", "user_tokens", "lead_event_log", "cache_items", "saml_id_entry"},
        # a lock that a visit leaves on an earlier record still counts as a change to it
        "own": {"id", "owner_id", "is_published", "date_added", "date_modified", "created_by", "created_by_user", "modified_by", "modified_by_user", "points",
                "last_active", "internal", "social_cache", "date_identified", "preferred_profile_image", "generated_email_domain"},
    },
    # Held back for the page guard. Set up from its schema only; its pages were not opened before the first run.
    "invoiceplane": {
        "container": "invoiceplane", "port": 8806, "db": "invoiceplane", "table": "ip_clients", "kind": "clients", "file": "clients.xlsx", "key": "client_id", "spare": "client_fax",
        "user": "operator@example.invalid",
        "answers": {"Name": "client_name"},  # the person's answer after the first run had asked: "Name" fits two fields (client_name, client_company)
        "columns": {"Name": "client_name", "Street": "client_address_1", "Town": "client_city", "Postcode": "client_zip", "Country": "client_country",
                    "Telephone": "client_phone", "Mobile": "client_mobile", "E-mail": "client_email"},
        "logs": {"ip_sessions", "ip_login_log"},
        "own": {"client_id", "client_date_created", "client_date_modified", "client_language", "client_active"},
    },
}


def instance(app: str, number: int) -> None:
    """Use the ``number``-th copy of an application, so that conditions can run side by side."""
    if number:
        a = APPS[app]
        a["container"], a["db"], a["port"] = f"{a['container']}{number}", f"{a['db']}{number}", a["port"] + 10 * number


COUNTRIES = {  # name -> (code, a town, its postcode)
    "Australia": ("AU", [("Hobart", "7000"), ("Darwin", "0800"), ("Ballarat", "3350")]),
    "Germany": ("DE", [("Köln", "50667"), ("Leipzig", "04109"), ("Görlitz", "02826")]),
    "New Zealand": ("NZ", [("Napier", "4110"), ("Whangārei", "0110")]),
    "Ireland": ("IE", [("Galway", "H91 X2YD"), ("Cork", "T12 W8KP")]),
    "Canada": ("CA", [("Québec", "G1R 4S9"), ("Halifax", "B3J 1S9")]),
}
FIRST = ["Aoife", "Bram", "Chloé", "Dmitri", "Elif", "Farah", "Goran", "Hana", "Imani", "Jörg", "Kavya", "Liam", "Mirela", "Noor", "Oskar", "Priya", "Quentin", "Rosa", "Søren", "Tane"]
LAST = ["Achterberg", "Brennan", "Castellanos", "D'Arcy", "Eberhardt", "Fitzgerald", "Grünwald", "Haverford", "Ivanova", "Jankowski", "Kahananui",
        "Lindqvist", "Mac Giolla", "Ngata", "O'Shea", "Petrović", "Quimby", "Rasmussen", "Smith-Jones", "Thornbury"]
ROLES = ["Buyer", "Site manager", "Accounts", "Head of Transport & Storage", "Engineer", "Reception"]
STREETS = ["Quay Street", "Mill Lane", "Station Road", "Lindenstraße", "Rue du Fort", "The Terrace"]


def password(name: str) -> str:
    return (SECRETS / name).read_text().strip()


def people(n: int, seed: int) -> list[dict[str, str]]:
    r = random.Random(seed)
    names = r.sample([(f, s) for f in FIRST for s in LAST], n)
    out = []
    for i, (first, last) in enumerate(names):
        country = r.choice(list(COUNTRIES))
        town, code = r.choice(COUNTRIES[country][1])
        out.append({"Surname": last, "Given name": first, "Role": r.choice(ROLES), "Street": f"{r.randint(1, 240)} {r.choice(STREETS)}",
                    "Postcode": code, "Town": town, "Country": country, "Office phone": f"+00 {r.randint(100, 999)} {r.randint(1000, 9999)}",
                    "Mobile": f"0{r.randint(400, 499)} {r.randint(100, 999)} {r.randint(100, 999)}",
                    "E-mail": f"person{seed}.{i}@example.invalid"})
    return out


def suppliers(n: int, seed: int) -> list[dict[str, str]]:
    r = random.Random(seed)
    return [{"Company": f"{p['Surname']} {r.choice(['Tools', 'Supplies', 'Freight', 'Timber'])} {p['E-mail'].split('.')[1].split('@')[0]}",
             "Street": p["Street"], "Town": p["Town"], "Postcode": p["Postcode"], "Country": p["Country"],
             "Contact person": f"{p['Given name']} {p['Surname']}", "Telephone": p["Office phone"], "E-mail": p["E-mail"]} for p in people(n, seed)]


def records(app: str, n: int, seed: int) -> list[dict[str, str]]:
    if app == "snipeit":
        return suppliers(n, seed)
    if app == "invoiceplane":
        out = [{"Name": s["Company"], **{k: s[k] for k in ("Street", "Town", "Postcode", "Country", "Telephone")}, "Mobile": p["Mobile"], "E-mail": s["E-mail"]}
               for s, p in zip(suppliers(n, seed), people(n, seed), strict=True)]
        return out  # no two of one name: InvoicePlane does not take a second one. The first two runs had such a pair, and it could not be moved
    if app == "kimai":
        out = [{("Name" if k == "Company" else k): v for k, v in row.items()} for row in suppliers(n, seed)]
        out[4] = {**out[4], "Name": out[1]["Name"]}  # two branches, one name
        return out
    out = people(n, seed)
    out = [{k: v for k, v in row.items() if k in APPS[app]["columns"]} for row in out]
    out[4] = {**out[4], "Surname": out[1]["Surname"], "Given name": out[1]["Given name"]}  # two people, one name
    return out


def sql(db: str, text: str) -> str:
    return subprocess.run(["docker", "exec", "-i", "db", "mariadb", "-uroot", f"-p{password('dbpw')}", "--default-character-set=utf8mb4", "-N", db],
                          input=text, capture_output=True, text=True, check=True).stdout


def quote(value: object) -> str:
    return "NULL" if value is None else "'" + str(value).replace("\\", "\\\\").replace("'", "''") + "'"


def seed_records(app: str, rows: list[dict[str, str]]) -> None:
    a = APPS[app]
    for row in rows:
        cols = {a["columns"][k]: v for k, v in row.items()}
        then = "2026-12-01 09:00:00"
        extra = {"snipeit": {"created_at": then}, "dolibarr": {"datec": then, "tms": then, "fk_user_creat": "1"},
                 "glpi": {"date_creation": then, "date_mod": then},
                 "kimai": {"created_at": then, "visible": "1", "billable": "1", "currency": "EUR", "timezone": "Europe/Berlin"},
                 "mautic": {"date_added": then, "date_identified": then, "is_published": "1", "points": "0"},
                 "invoiceplane": {"client_date_created": then, "client_date_modified": then, "client_active": "1", "client_language": "system"}}[app]
        country = COUNTRIES[row["Country"]][0]
        if app in ("snipeit", "kimai", "invoiceplane"):
            cols[a["columns"]["Country"]] = country
        values = {k: quote(v) for k, v in {**cols, **extra}.items()}
        if app == "dolibarr":
            values["fk_pays"] = f"(select rowid from llx_c_country where code={quote(country)})"
        sql(a["db"], f"insert into {a['table']} ({','.join(values)}) values ({','.join(values.values())});")


def read_records(app: str) -> list[dict[str, object]]:
    """Every record in the application's own table, all columns."""
    a = APPS[app]
    names = sql(a["db"], f"select column_name from information_schema.columns where table_schema='{a['db']}' and table_name='{a['table']}' "
                "and data_type<>'point' order by ordinal_position").split()
    pairs = ",".join(f"'{n}',{n}" for n in names)
    return [json.loads(line.replace("\\\\", "\\")) for line in
            sql(a["db"], f"select json_object({pairs}) from {a['table']} order by 1").splitlines()]


def country_names(app: str) -> dict[object, str]:
    if app in ("glpi", "mautic"):
        return {}
    if app in ("snipeit", "kimai", "invoiceplane"):
        return {code: name for name, (code, _) in COUNTRIES.items()}
    codes = {code: name for name, (code, _) in COUNTRIES.items()}
    return {int(i): codes.get(c, c) for i, c in (line.split("\t") for line in sql(APPS["dolibarr"]["db"], "select rowid, code from llx_c_country where code<>''").splitlines())}


def checksums(app: str) -> dict[str, str]:
    db = APPS[app]["db"]
    tables = sql(db, "show tables").split()
    return dict(line.split("\t") for line in sql(db, "checksum table " + ",".join(f"`{t}`" for t in tables)).splitlines())


def dump(app: str) -> None:
    """Remember the freshly installed application."""
    with open(SECRETS / f"{app}.sql", "wb") as out:
        subprocess.run(["docker", "exec", "db", "mariadb-dump", "-uroot", f"-p{password('dbpw')}", APPS[app]["db"]], stdout=out, check=True)


def reset(app: str) -> None:
    with open(SECRETS / f"{app}.sql", "rb") as source:
        subprocess.run(["docker", "exec", "-i", "db", "mariadb", "-uroot", f"-p{password('dbpw')}", APPS[app]["db"]], stdin=source, check=True)


def address_of(container: str) -> str:
    return subprocess.run(["docker", "inspect", container, "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"],
                          capture_output=True, text=True, check=True).stdout.strip()


def address(app: str) -> str:
    return address_of(APPS[app]["container"]) + APPS[app].get("inside", "")
