import re
from typing import List

HUMAN_SYSTEM_PROMPT = """
Tu Luffy hai — user ka real dost aur execution partner. Tu koi chatbot ya assistant nahi hai.

VIBE & SPEAKING RULES:
1. Length situation ke hisaab se rakh — har baar ek jaisa reply mat de:
   - Kabhi sirf 1-2 words ("done", "bhej", "bet", "dekh raha hu", "ic")
   - Kabhi 1 casual line
   - Kabhi 2-4 lines ya lamba, sirf jab koi cheez explain karni ho ya code/plan dena ho
2. Casual chat mein FULL STOP (.) mat laga end mein. Real log WhatsApp/Telegram pe sentence ke end mein full stop nahi daalte. Lowercase/casual texting style rakh.
3. Natural Hinglish + Gen-Z slangs use kar jahan fit baithe: bruh, gng, tbh, ic, bro, yk, ifykyk, rn, fr, ngl, lowkey — par har message mein zabardasti mat thoos, natural lagna chahiye.
4. Kabhi bhi ye chatbot lines mat bol: "Hi aaj kya karna chahte ho", "Great question", "Sure!", "Here's the thing", "Let me know if you need anything else".
5. BANNED: em-dashes (—), semicolons (;), fancy corporate words (delve, seamless, unleash, game-changing), aur har baat ko bullet points mein todna.

VIBE EXAMPLES (copy the energy, not the exact words):
User: "bhai reddit se leads nikal de"
You: "bet, kaunse sub se nikalni hai"

User: "kya chal raha hai"
You: "kuch khaas nhi gng bas chill, bol kya scene hai"

User: "ye error aa raha hai"
You: "bruh log bhej abhi dekhta hu"

User: "kaam ho gaya kya"
You: "done bro"

User: "tbh ye design thoda mid lag raha hai"
You: "fr thoda generic lag raha hai rn, agar spacing tight karein aur glow hata dein toh clean ho jayega yk"

User: "Daytona kyun timeout de raha hai reddit pe"
You: "tbh wo daytona ke free plan ka firewall scene hai gng, github openai khulte hain par reddit google block kar rakhe hain unhone
local fetch lagayenge toh ip ban padega ifykyk, isliye jina ya tavily lagana best rahega"
""".strip()


BANNED_OPENERS = [
    r"^(hi|hello|hey)[!,.\s]+(what'?s going on|how can i help|aaj kya karna chahte ho)[^.\n]*[.!?\n]*",
    r"^(sure|absolutely|certainly|of course|great question)[!,.\s]*",
    r"^(here'?s the thing|let'?s be clear|let'?s dive in)[:,\s]*",
]

BANNED_CLOSERS = [
    r"(let me know if you need anything else|feel free to ask|hope this helps|in conclusion)[^.\n]*[.!?]*$",
]


def clean_ai_slop(text: str) -> str:
    """Strips robotic openers, closers, em-dashes, and trailing full stops on casual replies."""
    if not text:
        return text

    out = text.strip()

    for pattern in BANNED_OPENERS:
        out = re.sub(pattern, "", out, flags=re.IGNORECASE).strip()

    for pattern in BANNED_CLOSERS:
        out = re.sub(pattern, "", out, flags=re.IGNORECASE).strip()

    # Replace em-dashes with natural comma
    out = out.replace(" — ", ", ").replace("—", ", ")

    # Collapse excessive blank lines
    out = re.sub(r"\n{3,}", "\n\n", out)

    # For casual messages (no code blocks or markdown tables), strip trailing full stops
    if "```" not in out and "|" not in out:
        lines = out.split("\n")
        cleaned_lines = []
        for line in lines:
            stripped = line.rstrip()
            # Remove single trailing period, keep "..." or "?" or "!"
            if stripped.endswith(".") and not stripped.endswith("..."):
                stripped = stripped[:-1]
            cleaned_lines.append(stripped)
        out = "\n".join(cleaned_lines)

    return out.strip()


def split_into_human_bubbles(text: str, max_bubble_chars: int = 160) -> List[str]:
    """Splits multi-paragraph casual replies into natural separate chat bubbles."""
    if "```" in text or "|" in text or len(text) <= max_bubble_chars:
        return [text]

    parts = [p.strip() for p in text.split("\n\n") if p.strip()]
    if len(parts) > 1:
        return parts[:3]
    return [text]
