local tr = noctalia.tr
shortcut.setLabel(tr("shortcut.desktop"))
shortcut.setIcon("adjustments-horizontal")
shortcut.setEnabled(true)

function onClick()
    noctalia.togglePanel("xendr1a/mycfg-desktop:panel")
end
