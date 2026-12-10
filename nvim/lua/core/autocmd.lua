local augroup = vim.api.nvim_create_augroup("UserConfig", { clear = true })

-- Highlight on yank
vim.api.nvim_create_autocmd("TextYankPost", {
  group = augroup,
  callback = function()
    vim.hl.on_yank({ higroup = "IncSearch", timeout = 180 })
  end,
})

-- Restore last cursor position (replaces unmaintained nvim-lastplace)
vim.api.nvim_create_autocmd("BufReadPost", {
  group = augroup,
  callback = function(ev)
    local exclude_ft = {
      gitcommit = true,
      gitrebase = true,
      hgcommit = true,
      svn = true,
      NvimTree = true,
      snacks_dashboard = true,
      help = true,
      qf = true,
    }
    if vim.bo[ev.buf].buftype ~= "" or exclude_ft[vim.bo[ev.buf].filetype] then
      return
    end
    local mark = vim.api.nvim_buf_get_mark(ev.buf, '"')
    local lcount = vim.api.nvim_buf_line_count(ev.buf)
    if mark[1] > 0 and mark[1] <= lcount then
      pcall(vim.api.nvim_win_set_cursor, 0, mark)
    end
  end,
})

-- Remove trailing whitespace on save
vim.api.nvim_create_autocmd("BufWritePre", {
  group = augroup,
  pattern = "*",
  callback = function(ev)
    -- Markdown / reStructuredText 的行尾空格可能有语义；diff 也需逐字保留。
    local ft = vim.bo[ev.buf].filetype
    if ft == "markdown" or ft == "rst" or ft == "diff" or not vim.bo[ev.buf].modifiable then
      return
    end
    local view = vim.fn.winsaveview()
    vim.cmd([[silent keepjumps keeppatterns %s/\s\+$//e]])
    vim.fn.winrestview(view)
  end,
})
