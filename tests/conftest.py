"""Salvaguarda geral dos testes com Tkinter (só vale para quem roda com pytest).

O Tk não aceita que uma Variable (StringVar etc.) seja coletada fora da thread
principal: se o coletor de lixo do Python rodar numa thread de trabalho no momento
errado, o processo cai com "Tcl_AsyncDelete: async handler deleted by the wrong
thread". Coletar aqui, na thread principal e logo depois de cada teste, tira
praticamente toda a chance de isso acontecer no meio da suíte.
"""
import gc

import pytest


@pytest.fixture(autouse=True)
def _coletar_lixo_na_thread_principal():
    yield
    gc.collect()
