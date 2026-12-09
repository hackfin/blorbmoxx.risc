# IRL extra supply to support assembly programs


import myirl.emulation.myhdl2irl as IRL

from myirl.emulation.factory_wrapper import method, _Wrapper, irl_factory_forwarder, DualUseFuncWrapper
from myirl.emulation.factory_class import factory
from myirl.simulation import _Testbench
from copy import copy


import ast

class ApplicationTransformer(IRL.MyIRLtransformer):
    _init_context = IRL.C_HDLFUNC

    def __init__(self, source, lineoffset):
        super().__init__(source, lineoffset)


    def visit_For(self, node):
        ctx = self.context[-1]
        if ctx in [IRL.C_BLOCK, IRL.C_CLASS, IRL.C_SEQ_UNROLL]:
            return node
        # elif ctx is C_RTLFUNC:
            # raise TypeError("`for` not allowed in RTL function")

        cl = lambda x: self._adjust(x, node)

        if isinstance(node.target, ast.Tuple):
            raise TypeError("Tuple iteration not supported")
        loopvarname = node.target.id

        # Do not put them in the loop var dict
        # self.loopvars[loopvarname] = True

        args = self.convert_loop_body(node)

        # del self.loopvars[loopvarname]

        self.visit(node.iter)

        context = self._get_block_context()
        seq = cl(ast.Name(id=context, ctx=ast.Load()))

        fname = cl(ast.Attribute(attr='For',
            value=seq,
            ctx=ast.Load()))

        v = cl(ast.Name(id=loopvarname, ctx=ast.Load()))

        for_call = cl(ast.Call(
            func=fname,
            args=[ v, node.iter ],
            keywords=[],
            ctx=ast.Load()
        ))

        arg_call = cl(ast.Call(
            func=for_call,
            args=args,
            keywords=[],
            ctx=ast.Load()
        ))

        return arg_call

    def visit_Assert(self, node):

        cl = lambda x: self._adjust(x, node)

        self.generic_visit(node.test)

        msg = node.msg
        if msg is None:
            msg = cl(node_from_arg("Failed in %s" % self.get_location(node)))

        assert_item = cl(ast.Attribute(attr='_assert',
            value=cl(ast.Name(id='self', ctx=ast.Load())),
            ctx=ast.Load()))

        assert_call = cl(ast.Call(
            func = assert_item,
            args=[node.test, msg],
            keywords=[],
            ctx=ast.Load()
        ))

        assert_expr = cl(ast.Expr(value=assert_call))

        return assert_expr


    def convert_body_x(self, node, context = None, \
        ctx = IRL.C_PROC):
        "New style granular yield representation"
        # This is meant for functions that don't touch any
        # flow control statements
        self.context.append(ctx)
        cl = lambda x: self._adjust(x, node)

        if context is not None:
            logic = cl(ast.arg(arg=context, annotation=None))
            args = cl(ast.arguments(args=[logic], posonlyargs=[],
                kwonlyargs=[], kw_defaults=[],
                vararg=None, kwarg=None, defaults=[]))
        elif ctx in (C_HDLFUNC, C_RTLFUNC):
            # Keep function args
            args = node.args
        else:
            args = cl(ast.arguments(args=[], posonlyargs=[],
                kwonlyargs=[], kw_defaults=[],
                vararg=None, kwarg=None, defaults=[]))

        body = self._walk_body(node, ctx)

        if len(self.signals) > 0:
            sigdecl = []
            for n, v in self.signals.items():
                stmt_assign = cl(ast.Assign(
                    targets=[
                        cl(ast.Name(id=n,
                        ctx=ast.Store()))
                    ],
                    value = v
                ))
                sigdecl.append(cl(stmt_assign))

            body = sigdecl + body

        if len(self.variables) > 0:
            vardecl = []
            for n, v in self.variables.items():

                s = cl(ast.Name(id="self", ctx=ast.Load()))

                v = cl(ast.Call(
                    func=cl(
                        ast.Attribute(id='Variable', value = s,
                        ctx=ast.Load())
                    ),
                    args=[cl(node_from_arg(n)), v],
                    keywords=[],
                    ctx=ast.Load()
                ))

                stmt_assign = cl(ast.Assign(
                    targets=[
                        cl(ast.Name(id=n,
                        ctx=ast.Store()))
                    ],
                    value = v
                ))

                vardecl.append(cl(stmt_assign))
            
            body = vardecl + body


        self.variables.clear() # Start empty for local variables

        process_fn = cl(ast.FunctionDef(
            name=node.name,
            args=args,
            body=body,
            decorator_list=node.decorator_list,
            returns=node.returns,
            ctx=ast.Load()
        ))

        self.context.pop()

        return process_fn

class forwarder(irl_factory_forwarder):
    "The identity forwarder"
    program = irl_factory_forwarder._identity
    sequence = irl_factory_forwarder._identity

class AsmFuncWrapper(DualUseFuncWrapper):
    #_transformer = ApplicationTransformer
    # We don't transform this one as a single standing function
    # Hence we use the custom wrapper below
	def was_casted(self):
		return len(self.gen_logic.body) > 0

	@property
	def logic(self):
		return self.gen_logic


class MyWrapper(_Wrapper):
    _replacements = { }
    _replacements.update(_Wrapper.global_replacements)
    _replacements['local_factory'] = forwarder
    global_replacements = _replacements
    _transformer = ApplicationTransformer

    @classmethod
    def register_forwarder(cls, name):
        cls.global_replacements[name] = forwarder

class local_factory(factory):
    @staticmethod
    def program(func):
        glob = copy(func.__globals__)
        # glob['cyrite_factory'] = forwarder

        def _factory_wrapper(self, *args, **kwargs):
            w = MyWrapper(self, func, glob)


            f = w.maybe_transpile()

            print(w.unparse())

            print("FUNC", f.__name__)
        
            ret = f(self, *args, **kwargs)

            print("DEBUG RET", ret.__name__)

            return ret

        return _factory_wrapper




