return {
  {
    "projekt0n/github-nvim-theme",
    name = "github-theme",
    lazy = false,
    priority = 1000,
    config = function()
      require("github-theme").setup({
        options = {
          transparent = true,
          terminal_colors = true,
          dim_inactive = false,
          styles = {
            comments = "italic",
            keywords = "NONE",
            types = "NONE",
          },
          modules = {
            cmp = true,
            fzf = true,
            gitsigns = true,
            illuminate = true,
            native_lsp = {
              enable = true,
              background = false,
            },
            nvimtree = true,
            treesitter = true,
            whichkey = true,
          },
        },
        groups = {
          github_dark_default = {
            CursorLine = { bg = "#161b22" },
            FloatBorder = { fg = "#30363d", bg = "NONE" },
            NormalFloat = { bg = "NONE" },
            WinSeparator = { fg = "#21262d" },
            Pmenu = { bg = "#161b22" },
            PmenuSel = { bg = "#264f78", style = "bold" },
            SnacksIndent = { fg = "#21262d" },
            SnacksIndentScope = { fg = "#58a6ff" },
            SnacksDashboardHeader = { fg = "#58a6ff" },
            SnacksDashboardKey = { fg = "#79c0ff" },
            SnacksDashboardIcon = { fg = "#58a6ff" },
            SnacksDashboardDesc = { fg = "#c9d1d9" },
            SnacksDashboardFooter = { fg = "#8b949e" },
          },
        },
      })
      vim.cmd.colorscheme("github_dark_default")
    end,
  },
}
