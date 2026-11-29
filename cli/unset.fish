# --no-scope-shadowing lets the function erase the caller's local variables too
function unset --no-scope-shadowing --description "Erase variables, like bash unset"
    set --erase $argv
end
