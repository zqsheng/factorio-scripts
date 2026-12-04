-- Project-local Python navigation for `gf`; load with Neovim's 'exrc' option.
local root = vim.fs.root(vim.fn.getcwd(), "pyproject.toml")
if not root then
  return
end

local site_packages = vim.fn.glob(root .. "/../.venv/lib/python*/site-packages", false, true)
local group = vim.api.nvim_create_augroup("AgentFactorioPythonPath", { clear = true })
vim.api.nvim_create_autocmd("FileType", {
  group = group,
  pattern = "python",
  callback = function()
    for _, path in ipairs(site_packages) do
      vim.opt_local.path:append(path)
    end
    vim.opt_local.suffixesadd:append(".py")
  end,
})
