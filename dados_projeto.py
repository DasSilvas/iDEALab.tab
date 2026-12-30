# -*- coding: utf-8 -*-
""" Janela para preencher os dados do projeto. Os valores ficam em Project
Information: podem mudar-se aqui ou lá, à mão.
"""

import clr

clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")

from Autodesk.Revit.DB import BuiltInParameter, StorageType, UnitUtils
from System.Windows import (FontWeights, GridLength, GridUnitType,
                            HorizontalAlignment, SizeToContent, TextWrapping,
                            Thickness, VerticalAlignment, Window,
                            WindowStartupLocation)
from System.Windows.Controls import (Border, Button, CheckBox, ColumnDefinition,
                                     ComboBox, Dock, DockPanel, Grid,
                                     Orientation, RowDefinition, ScrollViewer,
                                     ScrollBarVisibility, StackPanel, TextBlock,
                                     TextBox)
from System.Windows.Media import (Brushes, BrushConverter)

import pluviais as plu
import rpae_pluviais as regras

VERDE = "#0a5e55"
DEFEITO = "por defeito"

# ============================================================
# CAMPOS (alterar aqui): grupo, [(texto, parâmetro, tipo)]
# ============================================================

GRUPOS = [
    ("Projeto", [
        ("Número", "Numero Projeto", "texto"),
        ("Nome", "Nome do Projeto", "texto"),
        ("Morada", "Morada do Projeto", "texto"),
        ("Código postal", "Codigo Postal do Projeto", "texto"),
        ("Especialidade", "Especialidade", "texto"),
        ("Design Discipline", "Design Discipline", "texto")]),
    ("Cliente", [
        ("Nome", "Nome do Cliente", "texto"),
        ("Morada", "Morada do Cliente", "texto"),
        ("Código postal", "Codigo Postal do Cliente", "texto")]),
    ("Campos próprios do Revit", [
        ("Project Number", BuiltInParameter.PROJECT_NUMBER, "texto"),
        ("Project Name", BuiltInParameter.PROJECT_NAME, "texto"),
        ("Project Address", BuiltInParameter.PROJECT_ADDRESS, "texto"),
        ("Client Name", BuiltInParameter.CLIENT_NAME, "texto"),
        ("Project Issue Date", BuiltInParameter.PROJECT_ISSUE_DATE, "texto"),
        ("Project Status", BuiltInParameter.PROJECT_STATUS, "texto")]),
    ("Águas", [
        ("Cota de abastecimento (m)", "Cota Abastecimento (m)", "numero"),
        ("Pressão disponível (m.c.a.)", "Pressão Disponível (mca)",
         "numero")]),
    ("Pluviais", [
        ("Região pluviométrica", plu.P_REGIAO,
         [("", "{} ({})".format(regras.REGIAO, DEFEITO)),
          ("A", "A"), ("B", "B"), ("C", "C")]),
        ("Período de retorno (anos)", plu.P_RETORNO,
         [("", "{} ({})".format(regras.RETORNO, DEFEITO))]
         + [(str(n), str(n)) for n in sorted(regras.CURVAS)]),
        ("Coletores a secção cheia (parques)", plu.P_CHEIA, "sim")])]


# ============================================================
# PARÂMETROS
# ============================================================

def _parametro(info, nome):
    if isinstance(nome, BuiltInParameter):
        return info.get_Parameter(nome)
    return plu.parametro(info, nome)


def ler(p):
    """O valor como se escreve na janela."""
    if p.StorageType == StorageType.String:
        return p.AsString() or ""
    if p.StorageType == StorageType.Integer:
        return str(p.AsInteger()) if p.HasValue and p.AsInteger() else ""
    v = UnitUtils.ConvertFromInternalUnits(p.AsDouble(), p.GetUnitTypeId())
    texto = "{:.4f}".format(v).rstrip("0").rstrip(".")
    return texto if p.HasValue else ""


def numero(texto):
    return float(texto.strip().replace(",", "."))


def escrever(p, texto):
    if p.StorageType == StorageType.String:
        p.Set(texto)
    elif p.StorageType == StorageType.Integer:
        p.Set(int(texto or 0))
    else:
        p.Set(UnitUtils.ConvertToInternalUnits(
            numero(texto) if texto.strip() else 0.0, p.GetUnitTypeId()))


# ============================================================
# JANELA
# ============================================================

def _cor(x):
    return BrushConverter().ConvertFromString(x)


class Janela(object):

    def __init__(self, doc, titulo):
        self.info = doc.ProjectInformation
        self.linhas = []            # (nome, parâmetro, ler o controlo, antes)
        self.aceite = False
        w = self.window = Window()
        w.Title = titulo
        w.Width = 560
        w.SizeToContent = SizeToContent.Height
        w.MaxHeight = 760
        w.WindowStartupLocation = WindowStartupLocation.CenterScreen
        w.Background = Brushes.White
        w.FontSize = 13
        w.Content = self._conteudo(doc)

    def _conteudo(self, doc):
        fora = DockPanel()
        fora.Background = Brushes.White

        topo = Border()
        topo.Background = _cor(VERDE)
        topo.Padding = Thickness(16, 10, 16, 10)
        t = TextBlock()
        t.Text = doc.Title
        t.Foreground = Brushes.White
        t.FontWeight = FontWeights.SemiBold
        t.TextWrapping = TextWrapping.Wrap
        topo.Child = t
        DockPanel.SetDock(topo, Dock.Top)
        fora.Children.Add(topo)

        fundo = StackPanel()
        fundo.Margin = Thickness(16, 8, 16, 12)
        self.erro = TextBlock()
        self.erro.Foreground = _cor("#9c0006")
        self.erro.TextWrapping = TextWrapping.Wrap
        fundo.Children.Add(self.erro)
        botoes = StackPanel()
        botoes.Orientation = Orientation.Horizontal
        botoes.HorizontalAlignment = HorizontalAlignment.Right
        for texto, acao in (("Cancelar", self._cancelar),
                            ("Guardar", self._guardar)):
            b = Button()
            b.Content = texto
            b.MinWidth = 96
            b.Padding = Thickness(10, 5, 10, 5)
            b.Margin = Thickness(8, 4, 0, 0)
            b.Click += acao
            if texto == "Guardar":
                b.Background = _cor(VERDE)
                b.Foreground = Brushes.White
                b.IsDefault = True
            else:
                b.IsCancel = True
            botoes.Children.Add(b)
        fundo.Children.Add(botoes)
        DockPanel.SetDock(fundo, Dock.Bottom)
        fora.Children.Add(fundo)

        dentro = StackPanel()
        dentro.Margin = Thickness(16, 4, 16, 4)
        for nome, campos in GRUPOS:
            self._grupo(dentro, nome, campos)
        rolo = ScrollViewer()
        rolo.VerticalScrollBarVisibility = ScrollBarVisibility.Auto
        rolo.Content = dentro
        fora.Children.Add(rolo)
        return fora

    def _grupo(self, onde, nome, campos):
        t = TextBlock()
        t.Text = nome
        t.FontWeight = FontWeights.Bold
        t.Foreground = _cor(VERDE)
        t.Margin = Thickness(0, 10, 0, 4)
        onde.Children.Add(t)
        g = Grid()
        for largura in (GridLength(210),
                        GridLength(1, GridUnitType.Star)):
            c = ColumnDefinition()
            c.Width = largura
            g.ColumnDefinitions.Add(c)
        for n, (texto, parametro, tipo) in enumerate(campos):
            g.RowDefinitions.Add(RowDefinition())
            r = TextBlock()
            r.Text = texto
            r.TextWrapping = TextWrapping.Wrap
            r.VerticalAlignment = VerticalAlignment.Center
            r.Margin = Thickness(0, 3, 8, 3)
            x = self._campo(nome, texto, parametro, tipo)
            x.Margin = Thickness(0, 3, 0, 3)
            for k, e in enumerate((r, x)):
                Grid.SetRow(e, n)
                Grid.SetColumn(e, k)
                g.Children.Add(e)
        onde.Children.Add(g)

    def _campo(self, grupo, texto, parametro, tipo):
        p = _parametro(self.info, parametro)
        if p is None:
            x = TextBlock()
            x.Text = "não existe neste modelo"
            x.Foreground = Brushes.Gray
            return x
        antes = ler(p)
        if tipo == "sim":
            x = CheckBox()
            x.IsChecked = antes == "1"
            valor = lambda: "1" if x.IsChecked else ""
        elif isinstance(tipo, list):
            x = ComboBox()
            chaves = [k for k, v in tipo]
            opcoes = list(tipo)
            if antes.strip().upper() not in chaves:
                # O que lá estiver e não servir continua à vista
                opcoes.append((antes, antes + " (não serve)"))
                chaves.append(antes)
            for k, v in opcoes:
                x.Items.Add(v)
            x.SelectedIndex = (chaves.index(antes.strip().upper())
                               if antes.strip().upper() in chaves
                               else len(chaves) - 1)
            valor = lambda: chaves[x.SelectedIndex]
        else:
            x = TextBox()
            x.Text = antes
            x.Padding = Thickness(4, 3, 4, 3)
            # A morada do Revit pode ter várias linhas
            if parametro == BuiltInParameter.PROJECT_ADDRESS:
                x.AcceptsReturn = True
                x.MaxLines = 3
            valor = lambda: x.Text
        x.IsEnabled = not p.IsReadOnly
        self.linhas.append(("{}, {}".format(grupo, texto), p, valor, valor(),
                            tipo))
        return x

    def mudancas(self):
        """[(nome, parâmetro, texto)] do que mudou; ValueError se não der."""
        r = []
        for nome, p, valor, antes, tipo in self.linhas:
            v = valor()
            if v == antes:
                continue
            if tipo == "numero" and v.strip():
                try:
                    numero(v)
                except:
                    raise ValueError("{}: \"{}\" não é um número.".format(
                        nome, v))
            r.append((nome, p, v))
        return r

    def _guardar(self, quem, e):
        try:
            self.mudancas()
        except ValueError as erro:
            self.erro.Text = str(erro)
            return
        self.aceite = True
        self.window.Close()

    def _cancelar(self, quem, e):
        self.window.Close()
