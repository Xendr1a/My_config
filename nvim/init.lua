-- Bootstrap lazy.nvim
local lazypath = vim.fn.stdpath("data") .. "/lazy/lazy.nvim"
if not vim.uv.fs_stat(lazypath) then
  vim.fn.system({
    "git", "clone", "--filter=blob:none",
    "https://github.com/folke/lazy.nvim.git",
    "--branch=stable",
    lazypath,
  })
end
vim.opt.rtp:prepend(lazypath)

-- Load core settings FIRST (before plugins)
require("core.options")
require("core.keymaps")
require("core.autocmd")

-- Load plugins (lazy.nvim will handle setup; colorscheme loads at priority 1000)
require("lazy").setup("plugins", {
  install = { colorscheme = { "github_dark_default", "habamax" } },
  ui = { border = "rounded" },
  change_detection = { notify = false },
})
