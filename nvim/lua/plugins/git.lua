return {
  -- Git signs & inline blame (consolidates git-blame.nvim)
  {
    "lewis6991/gitsigns.nvim",
    event = { "BufReadPre", "BufNewFile" },
    opts = {
      signs = {
        add = { text = "▎" },
        change = { text = "▎" },
        delete = { text = "" },
        topdelete = { text = "‾" },
        changedelete = { text = "~" },
        untracked = { text = "┆" },
      },
      signs_staged = {
        add = { text = "▎" },
        change = { text = "▎" },
        delete = { text = "" },
        topdelete = { text = "‾" },
        changedelete = { text = "~" },
      },
      preview_config = {
        border = "rounded",
      },
      current_line_blame = false,
      current_line_blame_opts = {
        delay = 400,
      },
      current_line_blame_formatter = " <author>, <author_time:%Y-%m-%d> • <summary>",
    },
    config = function(_, opts)
      require("gitsigns").setup(opts)
      -- Keep compatibility with previous :GitBlameToggle habit
      vim.api.nvim_create_user_command("GitBlameToggle", function()
        require("gitsigns").toggle_current_line_blame()
      end, { desc = "Toggle inline git blame" })
    end,
  },
}
