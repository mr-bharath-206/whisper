import re


def travel_details(text):
    """Recognize common English, Telugu and mixed journey phrasing."""
    details = {}
    route = re.search(r"\bfrom\s+(.+?)\s+to\s+(.+?)(?=\s+(?:on|today|tomorrow|next|this|for|in|by|any|in the|రేపు|ఈరోజు)\b|[,.!?]|$)", text, re.I)
    if not route:
        route = re.search(r"(?:^|\s)([\w\u0c00-\u0c7f .-]+?)\s*(?:నుంచి|నుండి)\s*(.+?)(?:కి|కు)(?=\s|[,.!?]|$)", text)
    if not route:
        route = re.search(r"(?:^|\s)([\w.-]+)\s+to\s+([\w.-]+)", text, re.I)
    if not route:
        route = re.search(r"(?:^|\s)([\w.-]+)\s+(?:nunchi|nundi|nundi)\s+([\w.-]+)\s+ki\b", text, re.I)
    if route:
        details["origin"], details["destination"] = (part.strip() for part in route.groups())
    date = re.search(r"\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b|"
                     r"\b(?:today|tomorrow|day after tomorrow|(?:next |this )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b|"
                     r"\b(?:repu|ellundi|ee roju)\b|ఎల్లుండి|రేపు|ఈరోజు|ఈ రోజు|"
                     r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
                     r"aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2}(?:,?\s+\d{4})?\b", text, re.I)
    if date:
        details["date"] = date.group()
    cls = re.search(r"\b(?:1A|2A|3A|SL|CC|EC|GN|sleeper|general|chair car|AC first|first AC|second AC|third AC|any class)\b|స్లీపర్|ఏ క్లాస్ అయినా", text, re.I)
    if cls:
        details["class"] = cls.group()
    train = re.search(r"\b(?:any train|no preference|train (?:number |no\.? )?\d{5}|[\w.-]+ Express)\b|ఏ ట్రైన్ అయినా|ఏ రైలు అయినా", text, re.I)
    if train:
        details["train"] = train.group()
    return details
