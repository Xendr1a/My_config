return {
  -- Syntax highlighting (new API for nvim 0.12+)
  {
    "nvim-treesitter/nvim-treesitter",
    lazy = false,
    build = ":TSUpdate",
    config = function()
      local ts = require("nvim-treesitter")
      ts.setup({})

      local parsers = {
        "bash", "c", "cpp", "go", "gomod", "html", "css", "javascript",
        "typescript", "vue", "json", "lua", "python", "rust", "toml",
        "yaml", "markdown", "markdown_inline", "vim", "vimdoc", "query",
        "gitignore", "comment", "make", "regex",
      }
      local installed = ts.get_installed()
      local missing = {}
      for _, lang in ipairs(parsers) do
        if not vim.list_contains(installed, lang) then
          table.insert(missing, lang)
        end
      end
      if #missing > 0 then
        ts.install(missing)
      end

      vim.api.nvim_create_autocmd("FileType", {
        group = vim.api.nvim_create_augroup("TreesitterHighlight", { clear = true }),
        callback = function(args)
          pcall(vim.treesitter.start, args.buf)
        end,
      })
    end,
  },

  -- Auto-close brackets
  {
    "windwp/nvim-autopairs",
    event = "InsertEnter",
    opts = {},
  },

  -- Comments
  {
    "numToStr/Comment.nvim",
    opts = {},
    lazy = false,
  },

  -- Highlight all occurrences of word under cursor
  {
    "RRethy/vim-illuminate",
    event = { "BufReadPost", "BufNewFile" },
    config = function()
      require("illuminate").configure({
        delay = 100,
        filetypes_denylist = {
          "NvimTree", "Trouble", "TelescopePrompt", "fzf", "snacks_dashboard",
        },
      })
    end,
  },

  -- Inline Markdown rendering
  {
    "MeanderingProgrammer/render-markdown.nvim",
    ft = { "markdown" },
    dependencies = {
      "nvim-treesitter/nvim-treesitter",
      "nvim-tree/nvim-web-devicons",
    },
    opts = {
      heading = {
        sign = false,
        icons = { "󰲡 ", "󰲣 ", "󰲥 ", "󰲧 ", "󰲩 ", "󰲫 " },
      },
      code = {
        sign = false,
        width = "block",
        right_pad = 1,
        border = "thin",
      },
      checkbox = {
        enabled = true,
      },
    },
  },

  -- Highlight TODO / FIXME / NOTE / HACK comments
  {
    "folke/todo-comments.nvim",
    event = { "BufReadPost", "BufNewFile" },
    dependencies = { "nvim-lua/plenary.nvim" },
    opts = {
      signs = true,
    },
  },

  -- Inline color preview (#58a6ff, rgb(), hsl(), etc.)
  {
    "brenoprata10/nvim-highlight-colors",
    event = { "BufReadPost", "BufNewFile" },
    opts = {
      render = "virtual",
      virtual_symbol = "●",
      virtual_symbol_position = "inline",
      enable_hex = true,
      enable_short_hex = true,
      enable_rgb = true,
      enable_hsl = true,
      enable_named_colors = false,
      enable_tailwind = false,
    },
  },

  -- Markdown preview in browser
  {
    "iamcco/markdown-preview.nvim",
    cmd = { "MarkdownPreview", "MarkdownPreviewStop", "MarkdownPreviewToggle" },
    ft = { "markdown" },
    build = "cd app && npm install",
    init = function()
      vim.g.mkdp_filetypes = { "markdown" }
      vim.g.mkdp_auto_start = 0
      vim.g.mkdp_auto_close = 1
      vim.g.mkdp_refresh_slow = 0
      vim.g.mkdp_browser = "" -- 使用系统默认浏览器
    end,
  },
}
