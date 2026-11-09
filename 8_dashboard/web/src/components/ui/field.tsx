import { cn } from "@/utils";
import { createContext, useContext, useId, useMemo } from "react";

const FieldContext = createContext<{ id: string } | undefined>(undefined);

function useField() {
  return useContext(FieldContext);
}

// Gives the control inside it an id (Input reads it through useField).
function Field({ className, children, ...props }: React.ComponentProps<"div">) {
  const id = useId();
  const contextValue = useMemo(() => ({ id }), [id]);

  return (
    <FieldContext.Provider value={contextValue}>
      <div
        role="group"
        data-slot="field"
        data-orientation="vertical"
        className={cn(
          "group/field flex w-full flex-col gap-2 *:w-full data-[invalid=true]:text-red-500 dark:data-[invalid=true]:text-red-400 [&>.sr-only]:w-auto",
          className,
        )}
        {...props}
      >
        {children}
      </div>
    </FieldContext.Provider>
  );
}

export { Field, useField };
