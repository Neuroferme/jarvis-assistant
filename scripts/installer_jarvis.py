from pathlib import Path
from datetime import datetime

f = Path(r"{{INSTALL}}\scripts\ecoute_vocale.py")
code = f.read_text(encoding="utf-8-sig")

helper_anchor = "r = sr.Recognizer()"
start_marker = '            rep = requests.post("http://localhost:1234/v1/chat/completions", json={'
end_marker = '            parler(re.sub(r"<think>.*?</think>", "", rep, flags=re.DOTALL).strip())'

if code.count(helper_anchor) != 1:
    raise SystemExit("ERREUR : emplacement de la fonction introuvable. Aucun changement effectué.")

if code.count(start_marker) != 1 or code.count(end_marker) != 1:
    raise SystemExit("ERREUR : bloc conversationnel non reconnu. Aucun changement effectué.")

backup = f.with_name("ecoute_vocale_sauvegarde_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".py")
backup.write_text(code, encoding="utf-8")

helper = '''
def recherche_gemini(question):
    from ddgs import DDGS

    cle = os.getenv("GEMINI_API_KEY")
    if not cle:
        return "La clé Gemini est introuvable."

    try:
        with DDGS() as recherche:
            resultats = recherche.text(question, max_results=5)

        contexte = "\\n".join(
            f"Titre : {x['title']}\\nRésumé : {x['body']}\\nLien : {x['href']}"
            for x in resultats
        )

        if not contexte:
            return "Je n'ai pas trouvé de résultats sur Internet."

        url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent"

        reponse = requests.post(
            url,
            params={"key": cle},
            json={"contents": [{"parts": [{
                "text": "Réponds en français de façon naturelle et concise à cette question : "
                        + question + "\\n\\nRésultats Internet :\\n" + contexte
            }]}]},
            timeout=30
        )
        reponse.raise_for_status()
        return reponse.json()["candidates"][0]["content"]["parts"][0]["text"]

    except Exception as e:
        print("Erreur recherche Gemini :", e)
        return "Je rencontre un problème avec ma recherche Internet."


'''

code = code.replace(helper_anchor, helper + helper_anchor, 1)

new_block = '''            if re.match(r"^dis[ -]*moi\\\\b", dem, flags=re.IGNORECASE):
                question = re.sub(r"^dis[ -]*moi[ ,]*", "", dem, flags=re.IGNORECASE).strip()
                if question:
                    parler(recherche_gemini(question))
                else:
                    parler("Que veux-tu demander à Gemini ?")
                continue

            rep = requests.post("http://localhost:1234/v1/chat/completions", json={
                "model": "qwen3.5-4b",
                "reasoning_effort": "none",
                "max_tokens": 80,
                "messages": [
                    {"role": "system", "content": f"Tu es Jarvis sur Windows 11. {resume_faits()}. Réponds en une phrase courte. Si la question nécessite des informations récentes ou si tu ne connais pas sûrement la réponse, réponds uniquement [RECHERCHE_WEB]. N'invente jamais une réponse. /no_think"},
                    {"role": "user", "content": dem}
                ]
            }, timeout=20).json()["choices"][0]["message"]["content"]

            rep = re.sub(r"<think>.*?</think>", "", rep, flags=re.DOTALL).strip()

            if rep.startswith("[RECHERCHE_WEB]"):
                parler(recherche_gemini(dem))
            else:
                parler(rep)'''

start = code.index(start_marker)
end = code.index(end_marker, start) + len(end_marker)
code = code[:start] + new_block + code[end:]

f.write_text(code, encoding="utf-8")
print("INSTALLATION TERMINEE")
print("Sauvegarde :", backup)
print("Jarvis est prêt à être testé.")
