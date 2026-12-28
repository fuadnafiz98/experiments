"""Generate labeled synthetic document collections for reproducible evaluations."""
import csv
import json
import random
from pathlib import Path

from openpyxl import Workbook
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas

DOMAINS = [
    ("Service", "rollout", "interruption", "credit"),
    ("Freight", "shipment", "delay", "rebate"),
    ("Energy", "installation", "outage", "adjustment"),
    ("Facilities", "site", "disruption", "reimbursement"),
]
NAMES = "Alder Aspen Birch Cedar Cypress Dogwood Elm Fir Grove Hazel Holly Ivy Juniper Laurel Linden Maple Oak Pine Poplar Rowan Spruce Sycamore Willow Yew Ash Beech Chestnut Hemlock Magnolia Walnut".split()

def pdf(path, sections):
    page = canvas.Canvas(str(path), invariant=1)
    for title, lines in sections:
        page.setFont("Helvetica-Bold", 17)
        page.drawString(55, 745, title)
        page.setFont("Helvetica", 11)
        y = 704
        for line in lines:
            for part in simpleSplit(line, "Helvetica", 11, 475):
                page.drawString(55, y, part)
                y -= 18
            y -= 6
        page.showPage()
    page.save()

def xlsx(path, sheets):
    workbook = Workbook()
    workbook.remove(workbook.active)
    for name, rows in sheets:
        sheet = workbook.create_sheet(name)
        for row in rows:
            sheet.append(row)
    workbook.save(path)

def generate(directory):
    directory.mkdir(parents=True, exist_ok=True)
    corpus = directory / "files"
    corpus.mkdir(exist_ok=True)
    rng = random.Random(6122026)
    cases = []
    for i, name in enumerate(NAMES):
        domain, subject, incident, remedy = DOMAINS[i % len(DOMAINS)]
        account = f"{name} {domain}"
        prefix = name.lower()
        code, classification, band, registry = [f"{letter}-{rng.randrange(100000,999999)}" for letter in "CKBR"]
        amount, rate, threshold = rng.randrange(800, 3600)*100, rng.randint(2, 14), rng.randint(25, 100)
        actual = threshold + (rng.randint(2, 18) if i % 3 else -rng.randint(3, 11))
        qualifies = actual >= threshold
        credit = amount*rate//100 if qualifies else 0
        notice = rng.choice([45, 60, 75, 90])
        suffix = {
            "contract": f"{prefix}-signed-terms.pdf", "inventory": f"{prefix}-deployment.csv",
            "crosswalk": f"{prefix}-crosswalk.pdf", "rules": f"{prefix}-criteria.xlsx",
            "events": f"{prefix}-event-ledger.pdf", "rates": f"{prefix}-finance.xlsx",
            "archive": f"{prefix}-archive.pdf",
        }
        def path(key):
            return corpus / suffix[key]
        pdf(path("contract"), [
            (f"{account} | signed commercial terms", [
                f"The eligible production invoice for the {subject} is USD {amount}.",
                f"Approved {remedy} equals the eligible invoice multiplied by the applicable rate when the current threshold is met. Below the threshold the {remedy} is zero.",
                f"Finance registry reference {registry}. This is the executed agreement."]),
            (f"{account} | renewal procedure", [f"Written renewal notice for the signed agreement is due {notice} days before expiry."])])
        with path("inventory").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerows([["Account","Environment","Acceptance code"],[account,"Rehearsal",f"C-{rng.randrange(100000,999999)}"],[account,"Production",code]])
        pdf(path("crosswalk"), [
            (f"{account} | approved crosswalk", [f"Acceptance code {code} maps to operational class {classification}.", "Use the production code from the deployment register."]),
            (f"{account} | superseded crosswalk", [f"Retired mapping of {code} to class K-000000. Replaced by the approved crosswalk."])])
        xlsx(path("rules"), [
            ("Current criteria",[["Account","Operational class","Minimum minutes","Rate band"],[account,classification,threshold,band]]),
            ("Previous criteria",[["Account","Operational class","Minimum minutes","Rate band"],[account,classification,threshold+19,"B-000000"]])])
        pdf(path("events"), [
            (f"{account} | verified production event", [f"Verified uninterrupted {incident} for the production {subject}: {actual} minutes."]),
            (f"{account} | rehearsal event", [f"Rehearsal {incident} lasted {actual+20} minutes. Training record."])])
        xlsx(path("rates"), [
            ("Current rates",[["Account","Finance registry","Rate band","Credit percent"],[account,registry,band,rate]]),
            ("Historical rates",[["Account","Finance registry","Rate band","Credit percent"],[account,registry,band,rate+3]])])
        pdf(path("archive"), [
            (f"{account} | draft production {remedy} worksheet", [f"Early estimate for {account}: {remedy} of USD {amount//9}. Draft only.",
                f"Suggested threshold: {threshold+10} minutes. Suggested rate: {rate+4} percent."]),
            (f"{account} | audit example", [f"Training example: {amount//11} dollars of {remedy} after a {actual+5}-minute {incident}.",
                "Vendor bank details are outside this collection."])])
        def case(family, question, answer, *sources):
            cases.append({"id":f"{prefix}-{family}", "family":family, "domain":domain,
                          "split":"dev" if i<6 else "holdout", "question":question,"expected":str(answer),
                          "gold":[[suffix[key],locator] for key,locator in sources]})
        c=("contract","p1"); inv=("inventory","rows2-3"); x=("crosswalk","p1")
        rule=("rules","Current criteria!rows2-2"); event=("events","p1"); r=("rates","Current rates!rows2-2")
        case("direct",f"What is the signed eligible production invoice in USD for {account}?",amount,c)
        case("notice",f"How many days of renewal notice does the signed {account} agreement require?",notice,("contract","p2"))
        case("entity-join",f"Which operational class applies to the production {subject} for {account}?",classification,inv,x)
        case("revision",f"What is the current minimum uninterrupted impact in minutes for {account} production?",threshold,inv,x,rule)
        case("threshold",f"Did the verified {account} production {incident} meet the current minimum? Answer yes or no.","yes" if qualifies else "no",inv,x,rule,event)
        case("rate",f"What percentage applies to a qualifying {account} production {remedy}?",rate,inv,x,rule,r)
        case("calculation",f"What is the payable production {remedy} in dollars after the recorded {account} {incident}?",credit,
             *( (c,inv,x,rule,event,r) if qualifies else (c,inv,x,rule,event) ))
        case("abstention",f"What is the vendor bank routing number for {account}?", "insufficient evidence")
    (directory/"cases.json").write_text(json.dumps(cases,indent=2)+"\n")
    return len(cases)
