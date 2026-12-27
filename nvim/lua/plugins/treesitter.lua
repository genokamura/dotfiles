-- treesitter.lua  --  parsers, highlighting, indentation, text objects
--
-- The `main` branch of nvim-treesitter only installs parsers and queries;
-- highlighting itself is built into Neovim and is started per buffer below.
-- Its queries also tell the built-in gcc / gc how to comment JSX.
-- Needs Neovim >= 0.12, a C compiler and the `tree-sitter` CLI (install.sh).

local ensure_installed = {
  "bash", "c", "cpp", "css", "diff", "dockerfile", "go", "gomod",
  "html", "javascript", "json", "lua", "luadoc", "make",
  "markdown", "markdown_inline", "python", "query", "regex", "rust",
  "toml", "tsx", "typescript", "vim", "vimdoc", "yaml",
}

local function start(buf, lang)
  if not pcall(vim.treesitter.start, buf, lang) then return end
  if vim.treesitter.query.get(lang, "indents") then
    vim.bo[buf].indentexpr = "v:lua.require'nvim-treesitter'.indentexpr()"
  end
end

return {
  {
    "nvim-treesitter/nvim-treesitter",
    branch = "main",
    lazy = false, -- the plugin does not support lazy-loading
    build = ":TSUpdate",
    config = function()
      local ts = require("nvim-treesitter")
      local can_install = vim.fn.executable("tree-sitter") == 1
      if can_install then
        ts.install(ensure_installed)
      else
        vim.notify("tree-sitter CLI not found: parsers cannot be installed", vim.log.levels.WARN)
      end

      vim.api.nvim_create_autocmd("FileType", {
        group = vim.api.nvim_create_augroup("dotfiles_treesitter", { clear = true }),
        callback = function(event)
          local lang = vim.treesitter.language.get_lang(event.match)
          if not lang then return end
          if vim.treesitter.language.add(lang) then
            start(event.buf, lang)
          elseif can_install and vim.list_contains(ts.get_available(), lang) then
            -- Install the parser on first use, then highlight the waiting buffer.
            ts.install({ lang }):await(vim.schedule_wrap(function()
              local valid = vim.api.nvim_buf_is_valid(event.buf)
              if valid and vim.bo[event.buf].filetype == event.match and vim.treesitter.language.add(lang) then
                start(event.buf, lang)
              end
            end))
          end
        end,
      })

      -- Grow / shrink the selection by syntax node (Neovim >= 0.12.3).
      if vim.treesitter.select then
        local function select(target, key)
          return function()
            if vim.treesitter.get_parser(0, nil, { error = false }) then
              vim.treesitter.select(target, vim.v.count1)
            else
              vim.cmd.normal({ vim.v.count1 .. vim.keycode(key), bang = true })
            end
          end
        end
        vim.keymap.set({ "n", "x" }, "<C-space>", select("parent", "<C-space>"), { desc = "Select syntax node / grow selection" })
        vim.keymap.set("x", "<bs>", select("child", "<bs>"), { desc = "Shrink selection to child node" })
      end
    end,
  },

  {
    "nvim-treesitter/nvim-treesitter-textobjects",
    branch = "main",
    event = { "BufReadPost", "BufNewFile" },
    config = function()
      require("nvim-treesitter-textobjects").setup({
        select = { lookahead = true },
        move = { set_jumps = true },
      })

      local select = require("nvim-treesitter-textobjects.select")
      for lhs, query in pairs({
        af = "@function.outer", ["if"] = "@function.inner",
        ac = "@class.outer",    ic = "@class.inner",
        aa = "@parameter.outer", ia = "@parameter.inner",
      }) do
        vim.keymap.set({ "x", "o" }, lhs, function()
          select.select_textobject(query, "textobjects")
        end, { desc = "Select " .. query })
      end

      local move = require("nvim-treesitter-textobjects.move")
      for key, query in pairs({ f = "@function.outer", a = "@parameter.inner" }) do
        vim.keymap.set({ "n", "x", "o" }, "]" .. key, function()
          move.goto_next_start(query, "textobjects")
        end, { desc = "Next " .. query })
        vim.keymap.set({ "n", "x", "o" }, "[" .. key, function()
          move.goto_previous_start(query, "textobjects")
        end, { desc = "Previous " .. query })
      end
    end,
  },
}
