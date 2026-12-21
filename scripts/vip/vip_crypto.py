# -*- coding: utf-8 -*-
"""Clés de Jarvis : clé de données + clé de secours, copie scellée pour le concepteur.
Uniquement la bibliothèque standard de Python (rien à installer) :
 - X25519 (RFC 7748) pour la copie scellée (« boîte scellée » : seule la clé maître privée l'ouvre) ;
 - HMAC-SHA256 pour chiffrer (mode compteur) et signer chaque message (rien ne peut être modifié sans qu'on le voie) ;
 - scrypt pour transformer la clé de secours en clé de chiffrement."""
import os, hmac, hashlib, secrets, base64, json

P = 2 ** 255 - 19
A24 = 121665


def _decode_scalar(k):
    b = bytearray(k)
    b[0] &= 248
    b[31] &= 127
    b[31] |= 64
    return int.from_bytes(b, "little")


def x25519(k, u):
    """RFC 7748 : multiplication de point sur la courbe 25519. k, u = 32 octets."""
    k = _decode_scalar(k)
    x1 = int.from_bytes(u, "little") & ((1 << 255) - 1)
    x2, z2, x3, z3, swap = 1, 0, x1, 1, 0
    for t in range(254, -1, -1):
        kt = (k >> t) & 1
        swap ^= kt
        if swap:
            x2, x3, z2, z3 = x3, x2, z3, z2
        swap = kt
        A = (x2 + z2) % P; AA = A * A % P
        B = (x2 - z2) % P; BB = B * B % P
        E = (AA - BB) % P
        C = (x3 + z3) % P; D = (x3 - z3) % P
        DA = D * A % P; CB = C * B % P
        x3 = pow(DA + CB, 2, P)
        z3 = x1 * pow(DA - CB, 2, P) % P
        x2 = AA * BB % P
        z2 = E * (AA + A24 * E) % P
    if swap:
        x2, x3, z2, z3 = x3, x2, z3, z2
    return (x2 * pow(z2, P - 2, P) % P).to_bytes(32, "little")


BASE = (9).to_bytes(32, "little")


def cles_maitre():
    """-> (privee, publique) 32 octets chacune. La privée reste hors ligne chez le concepteur."""
    priv = os.urandom(32)
    return priv, x25519(priv, BASE)


def _h(cle, *morceaux):
    m = hmac.new(cle, digestmod=hashlib.sha256)
    for x in morceaux:
        m.update(x)
    return m.digest()


def chiffrer(cle, clair, aad=b""):
    """cle: 32 octets. -> nonce(16) + texte chiffré + signature(32)."""
    ke, km = _h(cle, b"jarvis-enc"), _h(cle, b"jarvis-mac")
    nonce = os.urandom(16)
    flux = b"".join(_h(ke, nonce, i.to_bytes(8, "big")) for i in range((len(clair) + 31) // 32))
    ct = bytes(a ^ b for a, b in zip(clair, flux))
    return nonce + ct + _h(km, aad, nonce, ct)


def dechiffrer(cle, blob, aad=b""):
    if len(blob) < 48:
        raise ValueError("données trop courtes")
    ke, km = _h(cle, b"jarvis-enc"), _h(cle, b"jarvis-mac")
    nonce, ct, tag = blob[:16], blob[16:-32], blob[-32:]
    if not hmac.compare_digest(tag, _h(km, aad, nonce, ct)):
        raise ValueError("clé fausse ou données abîmées")
    flux = b"".join(_h(ke, nonce, i.to_bytes(8, "big")) for i in range((len(ct) + 31) // 32))
    return bytes(a ^ b for a, b in zip(ct, flux))


def sceller(pub_maitre, clair):
    """Boîte scellée : seul le détenteur de la clé maître privée peut l'ouvrir."""
    ep = os.urandom(32)
    epub = x25519(ep, BASE)
    k = _h(x25519(ep, pub_maitre), epub, pub_maitre, b"jarvis-scelle")
    return epub + chiffrer(k, clair, epub)


def ouvrir_scelle(priv_maitre, blob):
    epub, reste = blob[:32], blob[32:]
    pub = x25519(priv_maitre, BASE)
    k = _h(x25519(priv_maitre, epub), epub, pub, b"jarvis-scelle")
    return dechiffrer(k, reste, epub)


# ---- clé de secours (texte lisible, 25 caractères, que la personne note) ----
ALPHA = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def nouvelle_cle_secours():
    s = "".join(secrets.choice(ALPHA) for _ in range(25))
    return "-".join(s[i:i + 5] for i in range(0, 25, 5))


def _depuis_texte(texte, sel):
    propre = "".join(c for c in texte.upper() if c.isalnum()).encode()
    return hashlib.scrypt(propre, salt=sel, n=2 ** 14, r=8, p=1, dklen=32)


def creer_profil(pub_maitre=None):
    """À l'installation. -> dict :
       cle_donnees  (32 octets, chiffre l'historique/la mémoire/les réglages, reste sur le PC, jamais envoyée en clair)
       cle_secours  (texte à noter par la personne)
       enveloppe    (la clé de données chiffrée par la clé de secours : sert à tout rouvrir)
       copie_scellee (si pub_maitre : la clé de secours scellée pour le concepteur, sinon None : cas « Non »)"""
    cd, cs, sel = os.urandom(32), nouvelle_cle_secours(), os.urandom(16)
    env = sel + chiffrer(_depuis_texte(cs, sel), cd, b"enveloppe")
    return {"cle_donnees": cd, "cle_secours": cs, "enveloppe": env, "copie_scellee": sceller(pub_maitre, cs.encode()) if pub_maitre else None}


def rouvrir_avec_secours(enveloppe, cle_secours):
    sel, blob = enveloppe[:16], enveloppe[16:]
    return dechiffrer(_depuis_texte(cle_secours, sel), blob, b"enveloppe")


def secours(enveloppe, copie_scellee, priv_maitre):
    """Côté concepteur, sur l'enveloppe reçue : rouvre la clé de données grâce à la copie scellée (aucune lecture des discussions)."""
    cs = ouvrir_scelle(priv_maitre, copie_scellee).decode()
    return rouvrir_avec_secours(enveloppe, cs), cs


def renouveler(cle_donnees, pub_maitre=None):
    """Après un dépannage : nouvelle clé de secours, nouvelle enveloppe, nouvelle copie scellée ; l'ancienne copie ne sert plus."""
    cs, sel = nouvelle_cle_secours(), os.urandom(16)
    env = sel + chiffrer(_depuis_texte(cs, sel), cle_donnees, b"enveloppe")
    return {"cle_secours": cs, "enveloppe": env, "copie_scellee": sceller(pub_maitre, cs.encode()) if pub_maitre else None}
