"""Relatório HTML do modem (para suporte ou arquivo). Abra no navegador e imprima em PDF."""
import html
import time


def _table(headers, rows):
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><tr>{head}</tr>{body}</table>" if rows else "<p><i>Sem dados.</i></p>"


def build_report(info, summary=None, checks=None, speed=None, findings=None, devices=None):
    """info: dict nome->valor; checks: [(teste, ok, detalhe)]; speed: (down, up, ms);
    findings: [(nivel, mensagem)]; devices: dict mac->{apelido, first, last, confiavel}."""
    parts = [f"<h1>Relatório do modem</h1><p>Gerado em {time.strftime('%d/%m/%Y %H:%M')}.</p>",
             "<h2>Conexão</h2>", _table(("Item", "Valor"), list((info or {}).items()) + list((summary or {}).items()))]
    parts += ["<h2>Testes de rede</h2>",
              _table(("Teste", "Resultado", "Detalhe"),
                     [(n, "OK" if ok else "FALHOU", d) for n, ok, d in (checks or [])])]
    if speed:
        parts.append(f"<p><b>Velocidade:</b> ↓ {speed[0]} Mbps · ↑ {speed[1]} Mbps · latência {speed[2]} ms</p>")
    parts += ["<h2>Segurança</h2>",
              _table(("Nível", "Descrição"), [(n.upper(), m) for n, m in (findings or [])])
              if findings else "<p>Nenhum problema encontrado (ou verificação não executada).</p>"]
    devs = [(v.get("apelido", ""), mac, "sim" if v.get("confiavel") else "não", v.get("first", ""), v.get("last", ""))
            for mac, v in (devices or {}).items()]
    parts += ["<h2>Aparelhos já vistos na rede</h2>",
              _table(("Apelido", "MAC", "Meu", "1ª vez", "Última vez"), devs)]
    css = ("body{font-family:Segoe UI,sans-serif;margin:32px;color:#1e293b}h1{color:#2563eb}"
           "table{border-collapse:collapse;margin-bottom:12px}th,td{border:1px solid #dbe2ea;padding:6px 10px;text-align:left}"
           "th{background:#2563eb;color:#fff}tr:nth-child(even){background:#f1f5f9}")
    return ("<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'><title>Relatório do modem</title>"
            f"<style>{css}</style></head><body>{''.join(parts)}</body></html>")
